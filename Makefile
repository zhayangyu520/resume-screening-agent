.PHONY: up down logs backend-test frontend-test test

up:
\tdocker compose up -d --build

down:
\tdocker compose down

logs:
\tdocker compose logs -f

backend-test:
\tdocker build -t resume-screening-backend-test -f backend/Dockerfile.test backend
\tdocker run --rm resume-screening-backend-test

frontend-test:
\tdocker build --target build -t resume-screening-frontend-test -f frontend/Dockerfile .
\tdocker run --rm resume-screening-frontend-test npm run lint

test: backend-test frontend-test
