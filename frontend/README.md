# OutpostHR Frontend

This is the optional Next.js dashboard for OutpostHR. The browser extension is the primary BambooHR in-page experience; this frontend gives a local or hosted dashboard view over the same OutpostHR API.

## Technology

- Next.js 16 with the App Router
- React 19
- JavaScript/JSX
- Tailwind CSS

## Local Development

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

Open `http://localhost:3000` and make sure the backend is running on the URL configured by `NEXT_PUBLIC_API_URL`.

## Routes

- `/` - OutpostHR dashboard
- `/dashboard` - dashboard route alias
- `/jobs` - BambooHR jobs and ranked applications

The browser and frontend call the FastAPI backend. Do not expose `DATABASE_URL`, BambooHR API keys, or AI provider keys through frontend environment variables.
