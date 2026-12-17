import { createServer } from 'node:http';
import { createHash, createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { readFile } from 'node:fs/promises';

const password = process.env.SURVEY_DEMO_PASSWORD;
if (!password || password.length < 6) throw new Error('Set SURVEY_DEMO_PASSWORD before starting the demo.');
const secret = randomBytes(32);
const port = Number(process.env.PORT || 8766);
const host = process.env.HOST || '127.0.0.1';
const secure = process.env.SURVEY_COOKIE_SECURE === '1';
if (!['127.0.0.1', 'localhost', '::1'].includes(host) && !secure)
  throw new Error('Non-local hosting requires HTTPS and SURVEY_COOKIE_SECURE=1.');
const html = await readFile(new URL('./demo.html', import.meta.url));
const digest = x => createHash('sha256').update(x).digest();
const expectedPassword = digest(password);
const mac = x => createHmac('sha256', secret).update(x).digest('hex');
const login = '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>연도변조사 데모 잠금</title><main style="max-width:26rem;margin:12vh auto;padding:1.5rem;font:1rem system-ui;color:#173550"><h1>연도변조사 데모</h1><p>비밀번호를 입력하면 데모가 열립니다.</p><form action="/login" method="post"><label>비밀번호 <input type="password" name="password" required maxlength="256" autocomplete="current-password"></label> <button>열기</button></form></main></html>';
let attempts = [];
const interval = 5 * 60_000;
const cookie = (value, age) => 'survey_session='+value+'; Max-Age='+age+'; Path=/; HttpOnly; SameSite=Strict'+(secure?'; Secure':'');
function validSession(req) {
  const value = req.headers.cookie?.match(/(?:^|;\s*)survey_session=(\d{1,14})\.([a-f0-9]{64})(?=;|$)/);
  return Boolean(value && Number(value[1]) > Date.now() && timingSafeEqual(Buffer.from(value[2],'hex'),Buffer.from(mac(value[1]),'hex')));
}
function reply(res,status,body,headers={}) {
  res.writeHead(status,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"frame-ancestors 'none'; form-action 'self'; base-uri 'none'",...headers});
  res.end(body);
}
createServer(async (req,res) => {
  try {
    if(req.method==='POST' && req.url==='/login'){
      attempts=attempts.filter(t=>Date.now()-t<interval);
      if(attempts.length>=8) return reply(res,429,'잠시 후 다시 시도하세요.',{'Retry-After':'300'});
      let body='';
      for await (const chunk of req) {
        body+=chunk;
        if(body.length>2048) return reply(res,413,'입력값이 너무 깁니다.');
      }
      const supplied=new URLSearchParams(body).get('password')||'';
      if(!timingSafeEqual(digest(supplied),expectedPassword)){
        attempts.push(Date.now());
        return reply(res,401,login.replace('<form','<p role="alert">비밀번호가 일치하지 않습니다.</p><form'));
      }
      const expires=String(Date.now()+7_200_000);
      return reply(res,303,'',{'Set-Cookie':cookie(expires+'.'+mac(expires),7200),Location:'/'});
    }
    if(req.method==='GET' && (req.url==='/' || req.url==='/index.html'))
      return reply(res,200,validSession(req)?html:login);
    return reply(res,404,'Not found');
  } catch { if(!res.headersSent) reply(res,400,'요청을 처리하지 못했습니다.'); }
}).listen(port,host,()=>console.log('Survey demo listening at '+host+':'+port));
