# Outpost

Outpost is a career-intelligence application for discovering, ranking, tailoring, and tracking job applications.

## Technology

- Next.js 16 with the App Router
- React 19
- JavaScript and JSX
- Tailwind CSS
- Official Next.js Node.js runtime

The frontend is JavaScript/JSX only. The API is a separate Python FastAPI service, and the PostgreSQL migration utilities are Python CLI modules.

## Requirements

- Node.js 22.13 or newer
- Python 3.10 or newer (for the API and database tools)
- npm

## Local development

Install the frontend dependencies from this directory:

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

## Commands

```bash
npm run dev    # Start the Next.js development server
npm run lint   # Check the source with ESLint
npm run build  # Create a production build
npm run start  # Run the production build
```

## Deployment

The project produces a standard Next.js Node.js build. It can be deployed to a Node.js host, a Docker-based platform, or a provider with native Next.js support.

Set production environment variables in the selected hosting provider rather than committing them to Git.

## Backend

The PostgreSQL-backed API is maintained separately in `../backend`, while database migrations and local PostgreSQL configuration are in `../db`. Each directory owns its dependencies and environment file.

The browser must call the backend API rather than connect directly to PostgreSQL. Never expose `DATABASE_URL` through frontend environment variables.
