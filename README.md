# QAssess — Quadrant Assessment System

A technical assessment platform for Quadrant IT Services.

## Stack
- Frontend: React + TypeScript + Vite
- Backend: Django REST Framework
- Database: PostgreSQL
- Local services: Docker Compose

## Current milestone
The candidate entry page is implemented with candidate details and a single assessment dropdown (EDI, ACE, API, Fullstack, DHL). The current form validates data in the browser and shows a preview confirmation; it does not yet create a real exam session. Backend authentication, persistence, question management, exam delivery and scoring are planned next.

## Run locally
```bash
docker compose up --build
```
Frontend: http://localhost:5173  
Backend: http://localhost:8000/api/health/

For frontend-only development:
```bash
cd frontend
npm install
npm run dev
```
