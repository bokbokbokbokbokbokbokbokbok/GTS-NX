# 연도변 건물 조사 · 공개 데모

가상 중심선과 건물 16동으로 조사 반경과 2D·3D 미리보기를 시연합니다. 실제 공구 자료와 API 키는 포함하지 않습니다. 결과는 CSV로 내보냅니다.

## 실행 (PowerShell 7, Node.js)

```powershell
cd survey-demo
$env:SURVEY_DEMO_PASSWORD = Read-Host "사용할 데모 비밀번호" -MaskInput
try { node server.mjs } finally { Remove-Item Env:SURVEY_DEMO_PASSWORD -ErrorAction SilentlyContinue }
```

http://127.0.0.1:8766/ 에서 같은 비밀번호로 접속하세요. 잠금은 실행 중인 서버에만 적용되며 공개 소스는 보호하지 않습니다. 외부 호스팅에는 HTTPS와 긴 전용 비밀번호를 사용하세요.

좌표 변환: Proj4js, 별첨 라이선스 참조.
