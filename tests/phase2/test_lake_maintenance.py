"""Synthetic public pages and temporary lake only; no financial data/network."""
import json
import pandas as pd
import numpy as np
import pytest
from research_platform.lake_maintenance import LakeMaintenance,complete_boundary,timestamp_ms,exclusive_collector,RateLimited
from research_platform.lake import Lake
from research_protocol.data_quality import check_candles,drop_exact_duplicates

START=int(pd.Timestamp('2020-01-01',tz='UTC').timestamp()*1000)
HOUR=3600000

def bars(count=4,micro=False):
    scale=1000 if micro else 1
    return [[(START+i*HOUR)*scale,'10','12','9',str(10+i/10),'50',(START+(i+1)*HOUR-1)*scale] for i in range(count)]

def collector(tmp_path,data,**kw):
    def fetch(symbol,tf,start,end,limit):return [v for v in data if start<=timestamp_ms(v[0])<=end][:limit]
    return LakeMaintenance(tmp_path,fetch,min_free_bytes=0,page_limit=2,**kw)

def catalog(tmp_path):return json.loads((tmp_path/'docs/phase2/dataset_catalog.json').read_text(encoding='utf-8'))['datasets']['TESTUSDT|1h']

def test_resume_then_increment_preserves_old_version_and_overlap(tmp_path):
    end=pd.Timestamp('2020-01-01T04:00Z')
    first=collector(tmp_path,bars(),max_requests=1).run(['TESTUSDT'],'1h',end)
    assert first['items'][0]['status']=='PAUSED_BUDGET'
    assert not (tmp_path/'docs/phase2/dataset_catalog.json').exists()
    second=collector(tmp_path,bars()).run(['TESTUSDT'],'1h',end)
    assert second['items'][0]['status']=='PUBLISHED'
    old=catalog(tmp_path);file=tmp_path/old['relative_path'];raw=file.read_bytes()
    third=collector(tmp_path,bars(6)).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T06:00Z'))
    assert third['items'][0]['status']=='PUBLISHED' and catalog(tmp_path)['rows']==6
    assert file.read_bytes()==raw and catalog(tmp_path)['version_history'][0]['sha256']==old['sha256']
    fourth=collector(tmp_path,bars(6)).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T06:00Z'))
    assert fourth['requests']==0 and fourth['items'][0]['status']=='CURRENT'
    path=tmp_path/'docs/recovery/evidence';path.mkdir(parents=True)
    (path/'dataset_catalog.json').write_text('{"datasets":{}}')
    lake=Lake(tmp_path)
    assert len(lake.frame('TESTUSDT','1h',dataset_sha256=old['sha256']))==4
    assert lake.verify('TESTUSDT','1h',old['sha256'])
    with pytest.raises(ValueError):lake.frame('TESTUSDT','1h',dataset_sha256='0'*64)

def test_conflicting_overlap_never_rewrites_previous_data(tmp_path):
    collector(tmp_path,bars()).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    old=catalog(tmp_path);before=(tmp_path/'docs/phase2/dataset_catalog.json').read_bytes()
    revised=bars(6);revised[3][4]='11.9'
    result=collector(tmp_path,revised).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T06:00Z'))
    assert result['items'][0]['error_type']=='IntegrityError'
    assert (tmp_path/'docs/phase2/dataset_catalog.json').read_bytes()==before
    assert (tmp_path/old['relative_path']).is_file()

def test_microseconds_normalized_and_incomplete_candle_rejected(tmp_path):
    result=collector(tmp_path,bars(micro=True)).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    assert result['items'][0]['status']=='PUBLISHED'
    assert catalog(tmp_path)['first_candle'].startswith('2020-01-01T00:00')
    broken=tmp_path/'broken'
    def fetch(*args):return bars(5)
    result=LakeMaintenance(broken,fetch,min_free_bytes=0).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    assert result['items'][0]['error_type']=='IntegrityError'
    assert not (broken/'docs/phase2/dataset_catalog.json').exists()

def test_corrupt_resume_pages_fail_closed(tmp_path):
    collector(tmp_path,bars(),max_requests=1).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    checkpoint=json.loads((tmp_path/'.research-local/lake_maintenance/TESTUSDT_1h.json').read_text())
    page=tmp_path/'.research-local/lake_maintenance'/checkpoint['pages'][0]['file'];page.write_bytes(b'corrupt')
    result=collector(tmp_path,bars()).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    assert result['items'][0]['error_type']=='IntegrityError'
    assert not (tmp_path/'docs/phase2/dataset_catalog.json').exists()

def test_storage_quota_never_removes_files_and_reports_pause(tmp_path):
    output=tmp_path/'data/research_phase2';output.mkdir(parents=True)
    protected=output/'preserved.txt';protected.write_text('KEEP')
    result=collector(tmp_path,bars(),storage_bytes=30).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    assert result['items'][0]['status']=='PAUSED_STORAGE' and protected.read_text()=='KEEP'
    assert result['progress_persisted'] is False

def test_rate_limit_halts_entire_batch(tmp_path):
    calls=[]
    def fetch(*args):calls.append(args);raise RateLimited()
    result=LakeMaintenance(tmp_path,fetch,min_free_bytes=0).run(['TESTUSDT','OTHERUSDT'],'1h')
    assert len(calls)==1 and len(result['items'])==1 and result['items'][0]['status']=='PAUSED_RATE_LIMIT'

def test_real_os_collector_mutex_rejects_second_holder(tmp_path):
    with exclusive_collector(tmp_path/'collector.lock'):
        with pytest.raises(RuntimeError):
            with exclusive_collector(tmp_path/'collector.lock'):pass
    with exclusive_collector(tmp_path/'collector.lock'):pass

@pytest.mark.parametrize('symbol',['../TEST','TEST/USDT','TEST?USDT','TEST-USDT'])
def test_symbol_cannot_escape_public_query_or_output(tmp_path,symbol):
    with pytest.raises(ValueError):collector(tmp_path,bars()).run([symbol],'1h')

def test_weekly_monday_grid_and_thirty_minute_supported():
    frame=pd.DataFrame({'open':10.,'high':12.,'low':9.,'close':11.,'volume':1.},index=pd.date_range('2020-01-06',periods=4,freq='W-MON',tz='UTC'))
    assert check_candles(frame,'TEST','1w').ok
    assert complete_boundary(pd.Timestamp('2020-01-12T12:00Z'),'1w')==pd.Timestamp('2020-01-06',tz='UTC')
    assert complete_boundary(pd.Timestamp('2020-01-01T12:45Z'),'30m')==pd.Timestamp('2020-01-01T12:30Z')

def test_dedup_never_confuses_equal_values_from_different_timestamps():
    index=pd.to_datetime(['2020-01-01','2020-01-02','2020-01-02'],utc=True)
    frame=pd.DataFrame({'open':[9.,10.,9.],'high':[12.,12.,12.],'low':[8.,8.,8.],'close':[9.,10.,9.],'volume':[1.,1.,1.]},index=index)
    cleaned,dropped,conflicts=drop_exact_duplicates(frame)
    assert len(cleaned)==3 and dropped==0 and conflicts==1
    same=pd.concat([frame.iloc[:2],frame.iloc[1:2]])
    cleaned,dropped,conflicts=drop_exact_duplicates(same)
    assert len(cleaned)==2 and dropped==1 and conflicts==0

@pytest.mark.parametrize('column',['open','high','low','close','volume'])
def test_nonfinite_ohlcv_is_never_approved(column):
    frame=pd.DataFrame({'open':[10.],'high':[12.],'low':[9.],'close':[11.],'volume':[1.]},index=pd.date_range('2020-01-01',periods=1,tz='UTC'))
    frame[column]=np.inf
    assert not check_candles(frame,'TEST','1d').ok

def test_completed_fetch_can_resume_failed_publication_without_refetch(tmp_path):
    from research_platform.lake_maintenance import StorageLimit
    instance=collector(tmp_path,bars())
    original=instance.write
    def fail_parquet(path,payload):
        if path.suffix=='.parquet':raise StorageLimit('synthetic publication interruption')
        return original(path,payload)
    instance.write=fail_parquet
    result=instance.run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    assert result['items'][0]['status']=='PAUSED_STORAGE'
    def no_network(*args):raise AssertionError('Fetched pages should be reused')
    resumed=LakeMaintenance(tmp_path,no_network,min_free_bytes=0,page_limit=2)
    result=resumed.run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T05:00Z'))
    assert result['requests']==0 and result['items'][0]['status']=='PUBLISHED'
    assert catalog(tmp_path)['collection_end_exclusive_utc'].startswith('2020-01-01T04:00')

def test_runtime_catalog_is_live_but_preserves_scientific_source(tmp_path):
    base=tmp_path/'docs/recovery/evidence';base.mkdir(parents=True)
    (base/'dataset_catalog.json').write_text('{"datasets":{}}')
    phase=tmp_path/'docs/phase2';phase.mkdir(parents=True)
    source=phase/'dataset_catalog.json';source.write_text('{"datasets":{}}')
    before=source.read_bytes();lake=Lake(tmp_path,refresh_interval=0)
    assert 'TESTUSDT|1h' not in lake.catalog
    data=bars()
    def fetch(symbol,tf,start,end,limit):return [v for v in data if start<=timestamp_ms(v[0])<=end][:limit]
    instance=LakeMaintenance(tmp_path,fetch,min_free_bytes=0,page_limit=2,catalog_path=tmp_path/'.research-local/lake_maintenance/catalog.json')
    assert instance.run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))['items'][0]['status']=='PUBLISHED'
    assert 'TESTUSDT|1h' in lake.catalog and source.read_bytes()==before
    assert lake.verify('TESTUSDT','1h')

def test_runtime_catalog_uses_prior_scientific_version_for_increment(tmp_path):
    collector(tmp_path,bars()).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    before=(tmp_path/'docs/phase2/dataset_catalog.json').read_bytes();old=catalog(tmp_path)
    data=bars(6)
    def fetch(symbol,tf,start,end,limit):return [v for v in data if start<=timestamp_ms(v[0])<=end][:limit]
    instance=LakeMaintenance(tmp_path,fetch,min_free_bytes=0,page_limit=2,catalog_path=tmp_path/'.research-local/lake_maintenance/catalog.json')
    assert instance.run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T06:00Z'))['items'][0]['rows']==6
    assert (tmp_path/'docs/phase2/dataset_catalog.json').read_bytes()==before
    runtime=json.loads(instance.catalog_path.read_text())['datasets']['TESTUSDT|1h']
    assert runtime['version_history'][0]['sha256']==old['sha256']

def test_manifest_write_interruption_resumes_fetched_pages(tmp_path):
    from research_platform.lake_maintenance import StorageLimit
    instance=collector(tmp_path,bars());original=instance.write
    def fail_catalog(path,payload):
        if path==instance.catalog_path:raise StorageLimit('synthetic manifest interruption')
        return original(path,payload)
    instance.write=fail_catalog
    assert instance.run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))['items'][0]['status']=='PAUSED_STORAGE'
    assert list((tmp_path/'data/research_phase2').glob('*.parquet'))
    def no_network(*args):raise AssertionError('No repeat network required')
    resumed=LakeMaintenance(tmp_path,no_network,min_free_bytes=0,page_limit=2)
    result=resumed.run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T05:00Z'))
    assert result['items'][0]['status']=='PUBLISHED' and result['requests']==0

def test_empty_listing_window_can_advance_after_new_listing(tmp_path):
    end=pd.Timestamp('2020-01-01T04:00Z')
    assert collector(tmp_path,[]).run(['TESTUSDT'],'1h',end)['items'][0]['status']=='NO_DATA'
    current=collector(tmp_path,[]).run(['TESTUSDT'],'1h',end)
    assert current['requests']==0
    result=collector(tmp_path,bars(6)).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T06:00Z'))
    assert result['items'][0]['status']=='PUBLISHED' and catalog(tmp_path)['rows']==6

def test_candle_with_short_close_time_is_not_complete(tmp_path):
    data=bars();data[0][6]=data[0][0]+100
    result=collector(tmp_path,data).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    assert result['items'][0]['error_type']=='IntegrityError'

def test_corrupt_cached_page_is_rejected_before_any_further_request(tmp_path):
    collector(tmp_path,bars(),max_requests=1).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    checkpoint=json.loads((tmp_path/'.research-local/lake_maintenance/TESTUSDT_1h.json').read_text())
    (tmp_path/'.research-local/lake_maintenance'/checkpoint['pages'][0]['file']).write_bytes(b'corrupt')
    calls=[]
    def fetch(*args):calls.append(args);return []
    result=LakeMaintenance(tmp_path,fetch,min_free_bytes=0).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    assert not calls and result['items'][0]['error_type']=='IntegrityError'

@pytest.mark.parametrize('value',[True,1.5,-1,'1.5','NaN'])
def test_timestamps_are_integer_units_not_guessed_float(value):
    with pytest.raises(ValueError):timestamp_ms(value)

def test_pinned_version_rejects_a_physical_checksum_mismatch(tmp_path):
    collector(tmp_path,bars()).run(['TESTUSDT'],'1h',pd.Timestamp('2020-01-01T04:00Z'))
    path=tmp_path/'docs/recovery/evidence';path.mkdir(parents=True)
    (path/'dataset_catalog.json').write_text('{"datasets":{}}')
    metadata=catalog(tmp_path);file=tmp_path/metadata['relative_path']
    # Same logical frame, different compression metadata is still physical tampering.
    frame=pd.read_parquet(file);frame.to_parquet(file,compression=None)
    assert not Lake(tmp_path).verify('TESTUSDT','1h',metadata['sha256'])

def test_partial_candle_quarantines_exact_raw_response_and_does_not_refetch(tmp_path):
    import gzip,hashlib
    from research_platform.lake_maintenance import PublicResponse
    data=bars();data[0][6]=data[0][0]+1234
    raw=json.dumps(data,indent=3).encode();calls=[]
    def fetch(*args):calls.append(args);return PublicResponse(data,raw)
    instance=LakeMaintenance(tmp_path,fetch,min_free_bytes=0)
    end=pd.Timestamp('2020-01-01T04:00Z')
    result=instance.run(['TESTUSDT'],'1h',end)
    item=result['items'][0];assert item['status']=='QUARANTINED'
    reason=item['reason'];assert reason['reason_code']=='CANDLE_DURATION_MISMATCH'
    path=tmp_path/'.research-local/lake_maintenance'/reason['raw_file']
    assert gzip.decompress(path.read_bytes())==raw
    assert reason['raw_sha256']==hashlib.sha256(raw).hexdigest()
    assert reason['encoding']=='http_response_bytes'
    repeated=instance.run(['TESTUSDT'],'1h',end+pd.Timedelta(days=1))
    assert repeated['items'][0]['status']=='QUARANTINED' and repeated['requests']==0 and len(calls)==1
    checkpoint=json.loads((instance.state/'TESTUSDT_1h.json').read_text())
    assert checkpoint['quarantine']==reason
    assert json.loads((instance.state/'last_run.json').read_text())['items'][0]['reason']==reason
    assert not instance.catalog_path.exists()

def test_quarantine_reinspection_is_explicit_and_preserves_original_evidence(tmp_path):
    bad=bars();bad[0][6]=bad[0][0]+1234
    instance=collector(tmp_path,bad)
    end=pd.Timestamp('2020-01-01T04:00Z')
    item=instance.run(['TESTUSDT'],'1h',end)['items'][0];old=instance.state/item['reason']['raw_file'];original=old.read_bytes()
    still=collector(tmp_path,bars()).run(['TESTUSDT'],'1h',end)
    assert still['requests']==0 and still['items'][0]['status']=='QUARANTINED'
    fixed=collector(tmp_path,bars(),reinspect_quarantine=True).run(['TESTUSDT'],'1h',end)
    assert fixed['items'][0]['status']=='PUBLISHED' and old.read_bytes()==original
    checkpoint=json.loads((instance.state/'TESTUSDT_1h.json').read_text())
    assert not checkpoint.get('quarantine') and len(checkpoint['quarantine_history'])==1

def test_quarantine_does_not_discard_valid_cached_pages(tmp_path):
    data=bars(6);data[2][6]=data[2][0]+10
    end=pd.Timestamp('2020-01-01T06:00Z')
    instance=collector(tmp_path,data)
    item=instance.run(['TESTUSDT'],'1h',end)['items'][0]
    assert item['status']=='QUARANTINED'
    checkpoint=json.loads((instance.state/'TESTUSDT_1h.json').read_text());ref=checkpoint['pages'][0]
    valid_page=instance.state/ref['file'];before=valid_page.read_bytes()
    result=collector(tmp_path,bars(6),reinspect_quarantine=True).run(['TESTUSDT'],'1h',end)
    assert result['items'][0]['status']=='PUBLISHED' and result['requests']==2
    assert valid_page.read_bytes()==before
