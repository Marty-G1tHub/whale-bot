import sys, time
from playwright.sync_api import sync_playwright
tabs=[("main","1-main"),("chips","2-chips"),("fp","3-footprint"),("opt","4-options"),("cov","5-coverage")]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",args=["--no-sandbox"])
    pg=b.new_page(viewport={"width":1440,"height":900},device_scale_factor=1.5)
    msgs=[]; pg.on("console",lambda m:msgs.append(m.text)); pg.on("pageerror",lambda e:msgs.append(str(e)))
    for t,name in tabs:
        pg.goto(f"http://127.0.0.1:8765/?tab={t}&coin=xyz:GOLD&n=50"); pg.wait_for_timeout(2500)
        pg.screenshot(path=f"screens/{name}.png",full_page=True); print(name)
    print(msgs); b.close()
