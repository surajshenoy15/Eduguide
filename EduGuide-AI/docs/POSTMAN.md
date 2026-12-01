# Postman testing guide

1. `docker compose up --build -d` from project root, with `.env` copied from `.env.example`.
2. Open Postman → Import → `postman/EduGuide-AI.postman_collection.json`.
3. Import `postman/EduGuide-Local.postman_environment.json` and select **EduGuide Local Demo**.
4. Run Student collection requests **01–14 in order**. Request 02 gets `123456` in demo mode, which is stored as `{{otp}}`; request 03 creates a cookie session. Request 05 saves `{{prediction_id}}`; request 07 saves `{{order_id}}`. Request 08 is DEMO ONLY.
5. Run Admin collection requests. It logs in with the admin email and password from `.env`. The **04 - Upload cutoff template CSV** request needs you to choose `frontend/public/cutoff-template.csv` using the File input. This example CSV is synthetic, not official KCET/COMEDK data. Once uploaded, request 05 publishes it.
6. Open `http://localhost:8000/docs` for all request schemas and manually test negative cases.

### Important testing restrictions

- Postman stores session tokens in an HttpOnly cookie; student and admin logins share the same cookie name. Run the flows in sequence or use separate Postman cookies/environments.
- The `Simulate ₹50 payment` route returns **404 in production**; never enable demo mode on the public internet.
- When transitioning to production, replace `{{base_url}}`, student email and admin credentials; use only real Cashfree sandbox payment flows first. Never use payment success redirects as proof of paid status.
- POSTs are authenticated by cookie and the frontend enforces Origin checking. Postman need not send a browser Origin.
- Server tests: `cd backend && pytest -q` (installs from `requirements-dev.txt` and uses isolated demo SQLite DB).
