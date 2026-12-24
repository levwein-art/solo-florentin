const {chromium}=require('playwright');const fs=require('fs');
const fav=fs.readFileSync('/mnt/project-files/design/solo-florentin-2026-12-22/logo/favicon.svg','utf8');const logo=fs.readFileSync('/mnt/project-files/design/solo-florentin-2026-12-22/logo/logo.svg','utf8');
(async()=>{const b=await chromium.launch();const p=await b.newPage();
await p.setViewportSize({width:720,height:720});
await p.setContent('<body style="margin:0;width:720px;height:720px;background:radial-gradient(circle at 50% 40%,#ffffff,#eef6f2);display:flex;align-items:center;justify-content:center"><div style="width:440px">'+fav.replace('<svg','<svg width="440" height="427"')+'</div></body>');
await p.screenshot({path:'profile.jpg',type:'jpeg',quality:92});
await p.setViewportSize({width:1640,height:624});
await p.setContent('<body style="margin:0;width:1640px;height:624px;background:linear-gradient(120deg,#0b332a,#14513f 55%,#1f7f67);display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:sans-serif;color:#e8f5ef"><div style="background:#fff;border-radius:28px;padding:34px 54px">'+logo.replace('<svg','<svg width="760" height="125"')+'</div><div style="margin-top:34px;font-size:40px;letter-spacing:.5px">Visa- und Reiseservice in Frankfurt · seit 1998</div><div style="margin-top:10px;font-size:28px;opacity:.8">soloflorentin.de</div></body>');
await p.screenshot({path:'cover.jpg',type:'jpeg',quality:90});await b.close();})();
