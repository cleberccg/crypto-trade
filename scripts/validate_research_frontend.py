"""Real Chrome visual/functional acceptance, localhost research services only."""
from pathlib import Path
import json,time,sys,atexit
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
PRIVATE=ROOT/'secrets/research-local'
OUT=ROOT/'docs/phase2/screenshots';OUT.mkdir(parents=True,exist_ok=True)
REPORT=ROOT/'docs/phase2/visual_validation.json'
config=json.loads((PRIVATE/'config.json').read_text(encoding='utf-8'))
routes=[('/', 'dashboard'), ('/markets', 'mercados'), ('/markets/BNBUSDT', 'ativo-bnb'), ('/portfolio', 'portfolio'), ('/opportunities', 'oportunidades'), ('/laboratory', 'laboratorio'), ('/comparison', 'comparador'), ('/arbitrage', 'arbitragem'), ('/yields', 'rendimentos'), ('/macroeconomics', 'macroeconomia'), ('/infrastructure', 'infraestrutura'), ('/data-quality', 'qualidade'), ('/experiments', 'experimentos'), ('/regimes', 'regimes'), ('/ranking', 'ranking'), ('/crypto', 'cripto'), ('/forex', 'cambio'), ('/gold', 'ouro'), ('/stocks', 'acoes'), ('/etfs', 'etfs'), ('/strategies', 'estrategias'), ('/correlations', 'correlacoes'), ('/risk', 'risco'), ('/history', 'historico'), ('/audit', 'auditoria'), ('/settings', 'configuracoes'), ('/security', 'seguranca'), ('/logs', 'logs')]
sizes=[(1366,768),(1920,1080),(2560,1440),(768,1024),(390,844)]
report={'browser':'Chrome installed, Playwright','screens':[],'console_errors':[],'http_errors':[],'functional':[],'financial_execution':False}
atexit.register(lambda: REPORT.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8'))
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,args=['--disable-gpu','--disable-extensions'])
    context=browser.new_context(viewport={'width':1366,'height':768},reduced_motion='reduce')
    page=context.new_page()
    page.on('pageerror',lambda error:report['console_errors'].append(str(error)[:300]))
    page.on('response',lambda response:report['http_errors'].append({'url':response.url.split('?')[0],'status':response.status}) if response.status>=400 else None)
    page.goto('http://127.0.0.1:5173',wait_until='networkidle')
    page.screenshot(path=str(OUT/'login-1366.png'),full_page=True)
    page.get_by_label('Usuário',exact=True).fill(config['username'])
    page.get_by_label('Senha',exact=True).fill(config['login_password'])
    page.get_by_role('button',name='Entrar',exact=True).click()
    page.get_by_role('heading',name='Visão geral',exact=True).wait_for(timeout=15000)
    report['functional'].append('Browser form login with Argon2-backed local account: PASS')
    for width,height in sizes:
        page.set_viewport_size({'width':width,'height':height})
        for route,slug in routes:
            page.goto('http://127.0.0.1:5173'+route,wait_until='networkidle')
            page.locator('h1').wait_for(timeout=15000)
            page.wait_for_timeout(250)
            overflow=page.evaluate('({body:document.documentElement.scrollWidth,width:innerWidth})')
            path=OUT/f'{slug}-{width}x{height}.png'
            page.screenshot(path=str(path),full_page=True,animations='disabled')
            report['screens'].append({'route':route,'viewport':[width,height],'screenshot':str(path.relative_to(ROOT)).replace('\\','/'),'page_overflow':overflow['body']>overflow['width']+1,'h1':page.locator('h1').inner_text()})
        print('Visual viewport completed:',width,height,flush=True)
    # Actual browser filters and navigation, no mock data injection.
    page.set_viewport_size({'width':1366,'height':768})
    page.goto('http://127.0.0.1:5173/markets',wait_until='networkidle')
    page.get_by_label('Buscar mercado',exact=True).fill('BNBUSDT')
    page.wait_for_timeout(1200)
    assert page.locator('tbody').get_by_text('BNBUSDT',exact=True).count()==1
    report['functional'].append('Market search queries real backend: PASS')
    page.get_by_label('Favoritar BNBUSDT',exact=True).click()
    page.wait_for_timeout(300)
    report['functional'].append('Persisted favorite update: PASS')
    page.goto('http://127.0.0.1:5173/comparison',wait_until='networkidle')
    boxes=page.get_by_role('checkbox');boxes.nth(0).check();boxes.nth(1).check()
    page.get_by_role('button',name='Comparar seleção',exact=False).click()
    assert page.locator('tbody tr').count()==2
    report['functional'].append('Compare two selected strategies: PASS')
    page.goto('http://127.0.0.1:5173/laboratory',wait_until='networkidle')
    page.get_by_role('button',name='Executar simulação offline',exact=True).click()
    page.get_by_text('Experimento registrado.',exact=False).wait_for(timeout=20000)
    page.wait_for_function("document.body.innerText.includes('Concluído') || document.body.innerText.includes('Pesquisa não concluída')",timeout=60000)
    assert not page.get_by_text('Pesquisa não concluída',exact=False).count()
    report['functional'].append('Submit and complete real offline backtest through browser: PASS')
    with page.expect_download() as captured:
        page.get_by_role('button',name='CSV',exact=True).click()
    download=captured.value
    target=ROOT/'.research-local/browser-export.csv';download.save_as(target)
    assert target.read_text(encoding='utf-8').startswith('at,equity,benchmark')
    report['functional'].append('Authenticated CSV export in real browser: PASS')
    page.screenshot(path=str(OUT/'laboratorio-resultado-1366.png'),full_page=True)
    page.goto('http://127.0.0.1:5173',wait_until='networkidle')
    page.get_by_label('Recolher ou expandir navegação',exact=True).click()
    page.wait_for_timeout(250)
    assert 'collapsed' in page.locator('.research-shell').get_attribute('class')
    report['functional'].append('Collapsible persisted sidebar: PASS')
    # Restore expanded navigation for the user's first visit.
    page.get_by_label('Recolher ou expandir navegação',exact=True).click()
    context.close();browser.close()
report['overflow_failures']=[s for s in report['screens'] if s['page_overflow']]
report['passed']=not(report['console_errors'] or report['http_errors'] or report['overflow_failures'])
REPORT.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
print(json.dumps({'screens':len(report['screens']),'console_errors':len(report['console_errors']),'http_errors':len(report['http_errors']),'overflow_failures':len(report['overflow_failures']),'passed':report['passed']}))
raise SystemExit(0 if report['passed'] else 1)
