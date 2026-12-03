from playwright.sync_api import sync_playwright
def clip(pg,a,b,path):
    r=pg.evaluate("""([a,b])=>{const h=[...document.querySelectorAll('h2')];if(!h[a])return null;const t=h[a].getBoundingClientRect().top+scrollY-8;
      const e=(b!=null&&h[b])?h[b].getBoundingClientRect().top+scrollY-12:document.documentElement.scrollHeight-90;return [t,e]}""",[a,b])
    if r: pg.screenshot(path=path,full_page=True,clip={"x":0,"y":r[0],"width":1440,"height":r[1]-r[0]})
    else: print("no h2",a)
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",args=["--no-sandbox"])
    ctx=b.new_context(viewport={"width":1440,"height":900},device_scale_factor=1.5,timezone_id="Asia/Shanghai",locale="zh-CN")
    pg=ctx.new_page(); msgs=[]; pg.on("pageerror",lambda e:msgs.append(str(e)))
    pg.goto("http://127.0.0.1:8765/?tab=opt"); pg.wait_for_timeout(3500)
    S="screens/6-opt-"
    def st(js,w=2500): pg.evaluate(js); pg.wait_for_timeout(w)
    pg.screenshot(path=S+"full.png",full_page=True)
    clip(pg,0,1,S+"1-rank-und.png"); clip(pg,1,2,S+"2-rank-contract.png"); clip(pg,2,3,S+"3-blocks.png"); clip(pg,3,4,S+"4-oi-maxpain.png"); clip(pg,4,None,S+"5-overlay-btc.png")
    st("setO('w','1d')"); clip(pg,0,1,S+"6-rank-und-1d.png")
    st("setO('ex','OKX')"); clip(pg,0,2,S+"7-rank-okx-1d.png")
    st("setO('ex','all');setO('ccy','ETH')"); clip(pg,3,None,S+"8-oi-overlay-eth.png")
    st("setO('ccy','XAU')"); clip(pg,3,None,S+"9-oi-overlay-xau-gold.png")
    print(msgs); b.close()
