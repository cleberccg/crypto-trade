"""Bounded functional Chrome acceptance. Screenshots only on relevant failure.
Uses localhost research services and the dedicated local research account only.
"""
from pathlib import Path
import argparse,json,os,time
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1]
RUNTIME=ROOT/'.research-local'
ROUTES=['/','/markets','/markets/BNBUSDT','/portfolio','/opportunities','/laboratory','/comparison','/arbitrage','/yields','/macroeconomics','/infrastructure','/data-quality','/experiments','/regimes','/ranking','/crypto','/forex','/gold','/stocks','/etfs','/strategies','/correlations','/risk','/history','/audit','/settings','/security','/logs']

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frontend-url',default='http://127.0.0.1:5173')
    parser.add_argument('--skip-backtest',action='store_true',help='Smoke only; explicitly records skipped execution/export checks.')
    args=parser.parse_args()
    address=urlsplit(args.frontend_url)
    if address.scheme!='http' or address.hostname not in {'127.0.0.1','localhost','::1'} or address.username or address.password or address.query or address.fragment:
        raise SystemExit('Only credential-free localhost research URL permitted')
    base=args.frontend_url.rstrip('/')
    config=json.loads((ROOT/'secrets/research-local/config.json').read_text(encoding='utf-8'))
    RUNTIME.mkdir(exist_ok=True)
    report={'browser':'real Chrome / Playwright','routes_checked':0,'mobile_checks':0,'functional':[],'console_errors':[],'http_errors':[],'failure_step':None,'screenshots':[],'financial_execution':False,'backtest_skipped':args.skip_backtest,'passed':False}
    page=None;step='browser startup';started=time.monotonic()
    with sync_playwright() as p:
        executable=os.environ.get('CHROME_EXECUTABLE','C:/Program Files/Google/Chrome/Application/chrome.exe')
        browser=p.chromium.launch(executable_path=executable,headless=True,args=['--disable-gpu','--disable-extensions'])
        context=browser.new_context(viewport={'width':1366,'height':768},reduced_motion='reduce')
        try:
            page=context.new_page()
            page.on('pageerror',lambda error:report['console_errors'].append(type(error).__name__))
            page.on('response',lambda response:report['http_errors'].append({'path':urlsplit(response.url).path,'status':response.status}) if response.status>=400 else None)
            step='local research login'
            page.goto(base,wait_until='networkidle')
            page.get_by_label('Usuário',exact=True).fill(config['username'])
            page.get_by_label('Senha',exact=True).fill(config['login_password'])
            page.get_by_role('button',name='Entrar',exact=True).click()
            page.get_by_role('heading',name='Visão geral',exact=True).wait_for(timeout=15000)
            report['functional'].append('Argon2-backed local login')
            for route in ROUTES:
                step='desktop route '+route
                page.goto(base+route,wait_until='networkidle')
                page.locator('h1').wait_for(timeout=15000)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'Page horizontal overflow'
                assert not report['console_errors'] and not report['http_errors'],'Browser/API failure'
                report['routes_checked']+=1
            step='mobile dashboard'
            page.set_viewport_size({'width':390,'height':844})
            page.goto(base,wait_until='networkidle')
            expect(page.get_by_role('heading',name='Visão geral',exact=True)).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'Mobile horizontal overflow'
            report['mobile_checks']=1
            page.set_viewport_size({'width':1366,'height':768})
            step='market search and preference persistence'
            page.goto(base+'/markets',wait_until='networkidle')
            page.get_by_label('Buscar mercado',exact=True).fill('BNBUSDT')
            expect(page.locator('tbody').get_by_text('BNBUSDT',exact=True)).to_have_count(1,timeout=15000)
            favorite=page.get_by_label('Favoritar BNBUSDT',exact=True)
            favorite.click();page.wait_for_timeout(300)
            # Restore the research user's original favorite instead of leaving test changes.
            favorite.click();page.wait_for_timeout(300)
            report['functional'].append('Real market search and favorite toggle/restoration')
            step='compare two strategies'
            page.goto(base+'/comparison',wait_until='networkidle')
            boxes=page.get_by_role('checkbox');boxes.nth(0).check();boxes.nth(1).check()
            page.get_by_role('button',name='Comparar seleção',exact=False).click()
            expect(page.locator('tbody tr')).to_have_count(2)
            report['functional'].append('Compare two selected strategies')
            if not args.skip_backtest:
                step='offline backtest and authenticated export'
                page.goto(base+'/laboratory',wait_until='networkidle')
                page.get_by_role('button',name='Executar simulação offline',exact=True).click()
                page.get_by_text('Experimento registrado.',exact=False).wait_for(timeout=20000)
                expect(page.get_by_role('button',name='CSV',exact=True)).to_be_enabled(timeout=60000)
                assert not page.get_by_text('Pesquisa não concluída',exact=False).count()
                with page.expect_download() as captured:
                    page.get_by_role('button',name='CSV',exact=True).click()
                target=RUNTIME/'browser-export.csv';captured.value.save_as(target)
                assert target.read_text(encoding='utf-8').startswith('at,equity,benchmark')
                report['functional'].append('Complete offline backtest and authenticated CSV export')
            step='sidebar preference restoration'
            page.goto(base,wait_until='networkidle')
            shell=page.locator('.research-shell');was_collapsed='collapsed' in (shell.get_attribute('class') or '')
            toggle=page.get_by_label('Recolher ou expandir navegação',exact=True)
            toggle.click();page.wait_for_timeout(250)
            assert ('collapsed' in (shell.get_attribute('class') or ''))!=was_collapsed
            toggle.click();page.wait_for_timeout(250)
            assert ('collapsed' in (shell.get_attribute('class') or ''))==was_collapsed
            report['functional'].append('Sidebar toggle/restoration')
            assert not report['console_errors'] and not report['http_errors'],'Browser/API failure'
            report['passed']=True
        except Exception as error:
            report['failure_step']=step
            report['error_type']=type(error).__name__
            if page is not None and not page.is_closed():
                try:
                    # Never capture a filled login password, even in ignored failure artifacts.
                    for field in page.locator('input[type=password]').all():field.fill('')
                    failures=RUNTIME/'playwright-failures';failures.mkdir(exist_ok=True)
                    shot=failures/f'failure-{time.time_ns()}.png'
                    page.screenshot(path=str(shot),full_page=True,animations='disabled')
                    report['screenshots'].append(shot.relative_to(ROOT).as_posix())
                except Exception:report['screenshot_capture_failed']=True
        finally:
            context.close();browser.close()
    report['elapsed_seconds']=round(time.monotonic()-started,2)
    (RUNTIME/'playwright-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({key:report[key] for key in ['passed','routes_checked','mobile_checks','functional','failure_step','screenshots','elapsed_seconds']},ensure_ascii=False))
    return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
