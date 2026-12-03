from playwright.sync_api import sync_playwright
def region(pg,a,b,path):
    box=pg.evaluate("""([a,b])=>{const h=[...document.querySelectorAll('main h2')];const r0=h[a]?h[a].getBoundingClientRect().top+scrollY-8:0;
      const r1=b!=null&&h[b]?h[b].getBoundingClientRect().top+scrollY-12:document.body.scrollHeight;return [r0,r1]}""",[a,b])
    pg.screenshot(path=path,full_page=True,clip={"x":0,"y":box[0],"width":1440,"height":box[1]-box[0]})
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",args=["--no-sandbox"])
    ctx=b.new_context(viewport={"width":1440,"height":900},device_scale_factor=1.5,timezone_id="Asia/Shanghai",locale="zh-CN")
    pg=ctx.new_page(); msgs=[]; pg.on("console",lambda m:msgs.append(m.text)); pg.on("pageerror",lambda e:msgs.append(str(e)))
    def go(tab,coin="xyz:GOLD",js=None,wait=3000):
        pg.goto(f"http://127.0.0.1:8765/?tab={tab}&coin={coin}"); pg.wait_for_timeout(2500)
        if js: pg.evaluate(js); pg.wait_for_timeout(wait)
    go("main","xyz:GOLD"); pg.screenshot(path="screens/v2-1-main-gold.png",full_page=True)
    go("main","xyz:XYZ100"); pg.screenshot(path="screens/v2-1b-main-xyz100.png",full_page=True)
    go("chips","xyz:XYZ100"); pg.screenshot(path="screens/v2-2-chips-xyz100.png",full_page=True)
    go("chips","xyz:GOLD"); pg.screenshot(path="screens/v2-2b-chips-gold.png",full_page=True)
    go("fp","xyz:GOLD"); 
    pg.evaluate("setM('w','1d')"); pg.wait_for_timeout(2500)
    box=pg.evaluate("(()=>{const r=document.querySelector('#fpsvg').getBoundingClientRect();return [r.left,r.top+scrollY,r.width,r.height]})()")
    pg.mouse.move(box[0]+box[2]*0.5, box[1]+box[3]*0.55-pg.evaluate("scrollY")); pg.wait_for_timeout(600)
    pg.screenshot(path="screens/v2-3-footprint-gold-hover.png",full_page=True)
    pg.evaluate("setM('w','1h')"); pg.wait_for_timeout(2500); pg.screenshot(path="screens/v2-3b-footprint-gold-1h.png",full_page=True)
    print(msgs); b.close()
