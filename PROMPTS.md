# AI Prompt Log

Chronological log of every raw prompt sent to an AI tool while working on this assessment.
Prompts are reproduced verbatim. Tool actions (terminal commands, browser checks) are not
prompts and are therefore not listed.

---

## Prompt 1 - 2026-12-15

Sent by the candidate to the coding agent (single prompt for the whole build).

```text
Check the current working directory. My GitHub repository is already initialized in:

C:\Users\Pratham P N\Downloads\test

Create the entire Quality Inspection & Scrap Containment Desk application inside this exact folder. Do not create another project folder or place files elsewhere.

First, inspect the existing files and Git status. Then:

1. Create DESIGN.md and ASSUMPTIONS.md before application code.
2. Build the backend using Python FastAPI and SQLite.
3. Build the frontend using React.
4. Implement inspection classification (PASS, REWORK, SCRAP).
5. Implement lot splitting with strict quantity conservation.
6. Implement rework limits of two cycles.
7. Implement automatic quarantine after two consecutive SCRAP readings.
8. Implement measurement voiding with mandatory reasons and audit history.
9. Implement role-based PIN authentication.
10. Implement the fail-closed dispatch API.
11. Create README.md, DECISIONS.md and PROMPTS.md.
12. Ensure the application runs locally on port 8080.
13. Create .gitignore and ensure API keys and .env files are never committed.

Work directly in the current folder. Do not just explain or provide code snippets. Actually create all files, install required dependencies if permitted, run tests, and fix errors.

Do not overwrite existing work without checking it first. Do not push to GitHub automatically. I will handle Git commits and pushing myself.

Prioritize a working application and critical safety rules over visual design.
```

No further AI prompts were used. Failures and corrections during the build are documented in
`DECISIONS.md` ("Where the AI was wrong and how I caught it").
