# MJ System URLs & Port Guide

**Date:** 2026-08-28  

---

### 1. The Right URL for the User Interface

To open and use the **MJ Chat Interface**, open this URL in your browser:

👉 **[http://localhost:1420](http://localhost:1420)** (or `http://127.0.0.1:1420`)

This is the interactive desktop web application where you can type prompts, view chat history, and see real-time streaming responses.

---

### 2. Explanation of Images

* **Image 1 (`http://127.0.0.1:8000/v1`):**
  - This is the **MJ AI Gateway** backend endpoint. It handles API requests from code (such as `/v1/chat/completions`), not raw browser pages.
* **Image 2 (`http://127.0.0.1:8765`):**
  - This is the **MJ Engine** FastAPI backend server. It serves API routes (`/chat`, `/ws`, `/health`, `/status`, `/docs`).
  - A friendly JSON index and `/docs` interactive Swagger page are available here.
