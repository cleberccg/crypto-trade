"""Bounded public-only lake maintenance. Preserves old files and experiment inputs."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path
import gzip, hashlib, io, json, os, re, shutil, time, uuid
import pandas as pd
from research_protocol.data_quality import TIMEFRAME_DELTA, check_candles, dataset_hash, drop_exact_duplicates

class StorageLimit(RuntimeError): pass
class IntegrityError(RuntimeError): pass
class RateLimited(RuntimeError): pass

@dataclass(frozen=True)
class PublicResponse:
    data: object
    raw_bytes: bytes

class Quarantined(IntegrityError):
    def __init__(self,record):
        super().__init__(record['reason_code']);self.record=record


def timestamp_ms(value):
    if isinstance(value,bool) or not isinstance(value,(int,str)) or (isinstance(value,str) and not re.fullmatch(r'[0-9]+',value)):raise ValueError('Timestamp must be an unsigned integer')
    value=int(value)
    if value<0:raise ValueError('Timestamp must be nonnegative')
    return value//1000 if value>=100_000_000_000_000 else value

def complete_boundary(now,timeframe):
    stamp=pd.Timestamp(now)
    if stamp.tzinfo is None: raise ValueError('UTC-aware time required')
    stamp=stamp.tz_convert('UTC')
    if timeframe=='1w': return stamp.normalize()-pd.Timedelta(days=stamp.weekday())
    return stamp.floor(TIMEFRAME_DELTA[timeframe])

@contextmanager
def exclusive_collector(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as handle:
        if path.stat().st_size==0: handle.write(b'0');handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc: raise RuntimeError('Research collector already running') from exc
        try: yield
        finally:
            handle.seek(0)
            if os.name=='nt': msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(handle.fileno(),fcntl.LOCK_UN)

class LakeMaintenance:
    def __init__(self,root,fetch,*,max_requests=180,max_seconds=180,storage_bytes=512*1024**2,min_free_bytes=256*1024**2,page_limit=1000,max_rows=500000,catalog_path=None,reinspect_quarantine=False):
        self.root=Path(root).resolve();self.fetch=fetch
        self.state=self.root/'.research-local/lake_maintenance';self.output=self.root/'data/research_phase2'
        self.catalog_path=Path(catalog_path).resolve() if catalog_path is not None else self.root/'docs/phase2/dataset_catalog.json'
        if self.catalog_path not in {self.root/'docs/phase2/dataset_catalog.json',self.state/'catalog.json'}:raise ValueError('Catalog must use the managed research location')
        for path in (self.state,self.output,self.catalog_path.parent):
            if self.root not in path.resolve().parents:raise ValueError('Research path escapes workspace')
            path.mkdir(parents=True,exist_ok=True)
        if not (1<=max_requests<=500 and 1<=max_seconds<=600 and 1<=page_limit<=1000 and storage_bytes>0 and max_rows>0):raise ValueError('Invalid maintenance limits')
        self.max_requests,self.max_seconds,self.storage_bytes,self.min_free_bytes,self.page_limit,self.max_rows=max_requests,max_seconds,storage_bytes,min_free_bytes,page_limit,max_rows
        self.requests=0;self.started=0;self.reinspect_quarantine=bool(reinspect_quarantine)
    def quota(self,additional):
        used=sum(p.stat().st_size for directory in (self.state,self.output) for p in directory.rglob('*') if p.is_file())
        if used+additional>self.storage_bytes or shutil.disk_usage(self.output).free-additional<self.min_free_bytes:raise StorageLimit('Research storage budget reached; no original files removed')
    def write(self,path,payload):
        path=Path(path);self.quota(len(payload))
        temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.part')
        try:
            with temporary.open('xb') as f:f.write(payload);f.flush();os.fsync(f.fileno())
            temporary.replace(path)
        finally:
            if temporary.exists():temporary.unlink()
    def json_write(self,path,value):self.write(path,json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False).encode())
    def catalog(self):
        return json.loads(self.catalog_path.read_text(encoding='utf-8-sig')) if self.catalog_path.exists() else {'datasets':{},'method':'PUBLIC_API_IMMUTABLE_INCREMENTAL'}
    def entry(self,key):
        latest=self.catalog()['datasets'].get(key)
        if latest:return latest
        for previous in (self.root/'docs/phase2/dataset_catalog.json',self.root/'docs/recovery/evidence/dataset_catalog.json'):
            if previous.exists():
                item=json.loads(previous.read_text(encoding='utf-8-sig'))['datasets'].get(key)
                if item:return item
        return None
    def prior_frame(self,entry):
        if not entry:return None
        relative=entry.get('relative_path',f'data/historical/{entry["symbol"]}_{entry["timeframe"]}.parquet')
        path=(self.root/relative).resolve()
        if self.root/'data' not in path.parents or path.suffix!='.parquet':raise IntegrityError('Dataset path outside data lake')
        if entry.get('file_sha256') and hashlib.sha256(path.read_bytes()).hexdigest()!=entry['file_sha256']:raise IntegrityError('Prior Parquet checksum mismatch')
        frame=pd.read_parquet(path)
        if 'open_time' in frame.columns:frame=frame.set_index('open_time')
        if dataset_hash(frame)!=entry['sha256']:raise IntegrityError('Prior logical checksum mismatch')
        return frame
    def read_pages(self,state):
        rows=[]
        for ref in state['pages']:
            path=self.state/ref['file']
            if path.name!=ref['file'] or self.state.resolve() not in path.resolve().parents:raise IntegrityError('Unsafe checkpoint page path')
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=ref['sha256']:raise IntegrityError('Checkpoint page checksum mismatch')
            page=json.loads(gzip.decompress(raw))
            if not isinstance(page,list) or len(page)!=ref['rows']:raise IntegrityError('Checkpoint row count mismatch')
            rows.extend(page)
            if len(rows)>self.max_rows:raise StorageLimit('Cached rows exceed dataset bound')
        return rows
    def quarantine(self,checkpoint,state,reason_code,raw_payload,*,encoding,details=None,reset_window=False):
        digest=hashlib.sha256(raw_payload).hexdigest();compressed=gzip.compress(raw_payload,mtime=0)
        filename=f"{state['symbol']}_{state['timeframe']}_{state['cursor_ms']}_{digest[:16]}.quarantine.json.gz"
        target=self.state/filename
        if not target.exists():self.write(target,compressed)
        elif target.read_bytes()!=compressed:raise IntegrityError('Quarantine evidence name collision')
        record={'reason_code':reason_code,'observed_at':datetime.now(timezone.utc).isoformat(),'symbol':state['symbol'],'timeframe':state['timeframe'],'cursor_ms':state['cursor_ms'],'end_ms':state['end_ms'],'raw_file':filename,'raw_sha256':digest,'gzip_sha256':hashlib.sha256(compressed).hexdigest(),'encoding':encoding,'details':details or {},'reset_window_on_reinspection':reset_window}
        state['quarantine']=record;self.json_write(checkpoint,state)
        raise Quarantined(record)
    def quarantine_result(self,record):
        path=self.state/record['raw_file']
        if path.name!=record['raw_file'] or self.state.resolve() not in path.resolve().parents:raise IntegrityError('Unsafe quarantine path')
        compressed=path.read_bytes()
        if hashlib.sha256(compressed).hexdigest()!=record['gzip_sha256'] or hashlib.sha256(gzip.decompress(compressed)).hexdigest()!=record['raw_sha256']:raise IntegrityError('Quarantine evidence checksum mismatch')
        return {'symbol':record['symbol'],'timeframe':record['timeframe'],'status':'QUARANTINED','error_type':'IntegrityError','reason':record,'reinspection_required':True}
    def collect_one(self,symbol,timeframe,end):
        if not re.fullmatch(r'[A-Z0-9]{3,24}',symbol) or timeframe not in TIMEFRAME_DELTA:raise ValueError('Unsupported instrument/timeframe')
        step=int(TIMEFRAME_DELTA[timeframe].total_seconds()*1000);key=symbol+'|'+timeframe
        checkpoint=self.state/f'{symbol}_{timeframe}.json';entry=self.entry(key);prior=self.prior_frame(entry)
        current=json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.exists() else None
        if current and current.get('quarantine'):
            self.quarantine_result(current['quarantine']) # Evidence must remain intact even for explicit reinspection.
            if not self.reinspect_quarantine:return self.quarantine_result(current['quarantine'])
            record=current.pop('quarantine');current.setdefault('quarantine_history',[]).append(record)
            if record.get('reset_window_on_reinspection'):
                current['pages']=[];current['complete']=False
                current['cursor_ms']=int(prior.index[-1].timestamp()*1000) if prior is not None and len(prior) else int(pd.Timestamp('2018-01-01',tz='UTC').timestamp()*1000)
            self.json_write(checkpoint,current)
        if current and current.get('empty_result') and current['end_ms']>=end:return {'symbol':symbol,'timeframe':timeframe,'status':'NO_DATA','requests':0}
        committed = bool(current and (current.get('empty_result') or (entry and current.get('result_sha256')==entry.get('sha256') and entry.get('collection_end_exclusive_utc')==pd.to_datetime(current['end_ms'],unit='ms',utc=True).isoformat())))
        if current and not committed:
            # A fetched window is not committed until its manifest is published.
            # Resume the exact frozen window even when fetching itself completed.
            if current.get('base_sha256')!=(entry or {}).get('sha256'):raise IntegrityError('Base dataset changed during interrupted collection')
            if current.get('symbol')!=symbol or current.get('timeframe')!=timeframe:raise IntegrityError('Checkpoint identity mismatch')
            state=current;end=state['end_ms']
            self.read_pages(state) # Verify cached pages BEFORE making further requests.
        else:
            start=int(prior.index[-1].timestamp()*1000) if prior is not None and len(prior) else int(pd.Timestamp('2018-01-01',tz='UTC').timestamp()*1000)
            if prior is not None and start+step>=end:return {'symbol':symbol,'timeframe':timeframe,'status':'CURRENT','requests':0}
            state={'symbol':symbol,'timeframe':timeframe,'base_sha256':(entry or {}).get('sha256'),'end_ms':end,'cursor_ms':start,'pages':[],'complete':False}
        while not state['complete']:
            if self.requests>=self.max_requests or time.monotonic()-self.started>=self.max_seconds:
                self.json_write(checkpoint,state);return {'symbol':symbol,'timeframe':timeframe,'status':'PAUSED_BUDGET','cursor_ms':state['cursor_ms']}
            cursor=state['cursor_ms'];self.requests+=1
            response=self.fetch(symbol,timeframe,cursor,end-1,self.page_limit)
            bars=response.data if isinstance(response,PublicResponse) else response
            raw_payload=response.raw_bytes if isinstance(response,PublicResponse) else json.dumps(bars,separators=(',',':'),allow_nan=True).encode()
            encoding='http_response_bytes' if isinstance(response,PublicResponse) else 'reencoded_decoded_public_response'
            def reject(code,details=None):self.quarantine(checkpoint,state,code,raw_payload,encoding=encoding,details=details)
            if not isinstance(bars,list):reject('RESPONSE_NOT_CANDLE_LIST')
            if len(bars)>self.page_limit:reject('RESPONSE_EXCEEDS_PAGE_LIMIT',{'rows':len(bars),'limit':self.page_limit})
            valid=[]
            for index,bar in enumerate(bars):
                if not isinstance(bar,list) or len(bar)<7:reject('MALFORMED_CANDLE',{'row':index})
                try:opened=timestamp_ms(bar[0]);closed=timestamp_ms(bar[6])
                except (TypeError,ValueError):reject('INVALID_TIMESTAMP_UNIT',{'row':index})
                if opened<cursor or opened>=end or closed>=end:reject('OUT_OF_WINDOW_CANDLE',{'row':index,'open_ms':opened,'close_ms':closed})
                if closed!=opened+step-1:reject('CANDLE_DURATION_MISMATCH',{'row':index,'open_ms':opened,'close_ms':closed,'expected_close_ms':opened+step-1,'expected_duration_ms':step,'actual_duration_ms':closed-opened+1})
                valid.append(bar)
            next_cursor=timestamp_ms(valid[-1][0])+step if valid else cursor
            if valid and (next_cursor<=cursor or any(timestamp_ms(a[0])>=timestamp_ms(b[0]) for a,b in zip(valid,valid[1:]))):reject('NONADVANCING_OR_UNSORTED_RESPONSE')
            raw=gzip.compress(json.dumps(valid,separators=(',',':'),allow_nan=False).encode(),mtime=0)
            filename=f'{symbol}_{timeframe}_{cursor}_{hashlib.sha256(raw).hexdigest()[:16]}.json.gz'
            page=self.state/filename
            if not page.exists():self.write(page,raw)
            state['pages'].append({'file':filename,'sha256':hashlib.sha256(raw).hexdigest(),'rows':len(valid)})
            state['cursor_ms']=next_cursor
            state['complete']=len(valid)<self.page_limit or next_cursor>=end
            self.json_write(checkpoint,state)
            if state['complete']:break
            if sum(v['rows'] for v in state['pages'])>self.max_rows:raise StorageLimit('Maximum rows per dataset reached; partitioned expansion required')
        frames=[]
        if prior is not None:frames.append(prior)
        rows=[]
        for bar in self.read_pages(state):
            rows.append({'open_time':pd.to_datetime(timestamp_ms(bar[0]),unit='ms',utc=True),**{k:float(bar[i]) for k,i in [('open',1),('high',2),('low',3),('close',4),('volume',5)]}})
        if rows:frames.append(pd.DataFrame(rows).set_index('open_time'))
        if not frames:
            state['empty_result']=True;self.json_write(checkpoint,state)
            return {'symbol':symbol,'timeframe':timeframe,'status':'NO_DATA'}
        frame,dropped,conflicts=drop_exact_duplicates(pd.concat(frames).sort_index(kind='stable'))
        if conflicts:self.quarantine(checkpoint,state,'CONFLICTING_HISTORICAL_OVERLAP',json.dumps(self.read_pages(state),separators=(',',':')).encode(),encoding='reencoded_decoded_public_page_sequence',details={'conflicting_rows':conflicts},reset_window=True)
        if len(frame)>self.max_rows:raise StorageLimit('Maximum rows per dataset exceeded')
        report=check_candles(frame,symbol,timeframe,expected_end=pd.to_datetime(end,unit='ms',utc=True))
        if set(report.flags)-{'GAPS_PRESENT','STALE_LAST_CANDLE_OR_DELISTED'}:self.quarantine(checkpoint,state,'INVALID_OHLCV_OR_GRID',json.dumps(self.read_pages(state),separators=(',',':'),allow_nan=True).encode(),encoding='reencoded_decoded_public_page_sequence',details={'quality_flags':report.flags},reset_window=True)
        file=self.output/f'{symbol}_{timeframe}_{report.sha256[:16]}.parquet'
        if file.exists():
            if dataset_hash(pd.read_parquet(file))!=report.sha256:raise IntegrityError('Immutable version name collision')
        else:
            buffer=io.BytesIO();frame.to_parquet(buffer,compression='zstd');self.write(file,buffer.getvalue())
        history=[]
        if entry:
            history=[*entry.get('version_history',[]),{k:v for k,v in entry.items() if k!='version_history'}]
        metadata={'symbol':symbol,'timeframe':timeframe,'relative_path':file.relative_to(self.root).as_posix(),'rows':len(frame),'first_candle':report.first_candle,'last_candle':report.last_candle,'sha256':report.sha256,'hash_kind':'logical_ohlcv_sha256','file_sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'quality_flags':report.flags,'quality':report.as_dict(),'collected_at':datetime.now(timezone.utc).isoformat(),'source':'Public GET https://data-api.binance.vision/api/v3/klines','source_pages':state['pages'],'base_sha256':state.get('base_sha256'),'listing_date':None,'first_observed_candle_is_not_certified_listing':True,'survivorship_bias_not_eliminated':True,'usage_classification':'DEVELOPMENT_NOT_INDEPENDENT_OOS','version_history':list({v['sha256']:v for v in history}.values()),'exact_duplicates_dropped':dropped,'collection_end_exclusive_utc':pd.to_datetime(end,unit='ms',utc=True).isoformat()}
        state['result_sha256']=report.sha256
        self.json_write(checkpoint,state)
        catalog=self.catalog();catalog['datasets'][key]=metadata;self.json_write(self.catalog_path,catalog)
        return {'symbol':symbol,'timeframe':timeframe,'status':'PUBLISHED','rows':len(frame),'sha256':report.sha256,'quality_flags':report.flags}
    def run(self,symbols,timeframe,now=None):
        if timeframe not in TIMEFRAME_DELTA:raise ValueError('Unsupported timeframe')
        if not symbols or len(symbols)>32 or any(not re.fullmatch(r'[A-Z0-9]{3,24}',v) for v in symbols):raise ValueError('Invalid bounded universe')
        self.started=time.monotonic();self.requests=0;end=int(complete_boundary(now or datetime.now(timezone.utc),timeframe).timestamp()*1000)
        output=[]
        with exclusive_collector(self.state/'collector.lock'):
            for symbol in dict.fromkeys(symbols):
                try:output.append(self.collect_one(symbol,timeframe,end))
                except Quarantined as exc:output.append(self.quarantine_result(exc.record))
                except StorageLimit:output.append({'symbol':symbol,'timeframe':timeframe,'status':'PAUSED_STORAGE'});break
                except RateLimited:output.append({'symbol':symbol,'timeframe':timeframe,'status':'PAUSED_RATE_LIMIT'});break
                except Exception as exc:output.append({'symbol':symbol,'timeframe':timeframe,'status':'ERROR','error_type':type(exc).__name__})
            report={'at':datetime.now(timezone.utc).isoformat(),'items':output,'requests':self.requests,'elapsed_seconds':round(time.monotonic()-self.started,2),'request_budget':self.max_requests,'wall_budget_seconds':self.max_seconds,'storage_budget_bytes':self.storage_bytes,'mode':'RESEARCH_ONLY','financial_execution_authorized':False}
            try:self.json_write(self.state/'last_run.json',report)
            except StorageLimit:report['progress_persisted']=False
        return report
