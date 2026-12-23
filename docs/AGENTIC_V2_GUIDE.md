# TracePilot v2 — Agentic Upgrade Guide (Easy Hinglish)

> **Purpose:** Yeh doc aapko batata hai ki v2 me humne TracePilot ko 1-shot log reader se **true Agentic SRE System** kaise banaya — bina idle API cost badhaye!

---

## 1. v2 Me Kya-Kya Naya Add Hua?

### A) Dynamic Axiom APL Querying ([axiom_tools.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/axiom_tools.py))
- **Kya karta hai:** Agent ab sirf `docker logs --tail 200` pe dependent nahi hai. Agar `AXIOM_TOKEN` aur `AXIOM_DATASET` set hain, toh `LogAnalyzerAgent` ko 2 naye tools milte hain:
  1. `get_axiom_schema()` — dataset ke field names dekhne ke liye.
  2. `run_axiom_apl(apl, hours_back)` — agent **khud APL query likh ke** Axiom API pe run karta hai (safety: sirf read-only queries allowed hain aur max 50 rows cap hai).

### B) Read-Only GitHub Commit Correlation ([github_tools.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/github_tools.py))
- **Kya karta hai:** Agar `GITHUB_REPO` set hai, toh agent `get_recent_commits()` aur `get_file_snippet(path, start, end)` call karke check kar sakta hai ki *"kya kisi recent commit ne yeh bug ya `KeyError` introduce kiya?"*

### C) Zero-LLM-Cost Proactive Watchdog ([watchdog.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/watchdog.py))
- **Kya karta hai:** `GET /api/watchdog/alerts` Docker containers scan karta hai (`exited`, `unhealthy`, etc.) **bina 1 bhi LLM token kharch kiye**. Agar koi container down dikhe, toh UI ke top bar me red **`Watchdog: N Down`** badge dikhta hai.

### D) Episodic Incident Memory ([memory.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/memory.py))
- **Kya karta hai:** Jab aap kisi incident ka fix **Approve & Execute** karte ho, toh TracePilot uska 1-paragraph postmortem automatically `runbooks/learned_incidents.md` me save kar deta hai — taaki agli baar `RunbookRAGAgent` us purane fix ko turant yaad rakh sake.

### E) Live Agent Thinking Stream (SSE) ([agents.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/agents.py), [api.py](file:///c:/Users/user/Documents/logger_agents/src/tracepilot/api.py), [App.jsx](file:///c:/Users/user/Documents/logger_agents/frontend/src/App.jsx))
- **Kya karta hai:** `POST /api/triage/stream` real-time Server-Sent Events (SSE) bhejta hai. Jab aap **Run Triage** dabate ho, toh UI pe live dikhta hai ki kaunsa agent start hua aur kaunsa tool call chal raha hai!

---

## 2. Enable Kaise Karein? (Optional Env Vars)
`.env` ya `.env.gcp` me bas yeh add kar do:
```env
AXIOM_TOKEN=xaat-...
AXIOM_DATASET=modeva
GITHUB_REPO=Parth-Srivastava-bithub/GPU_AGGREGATOR
```
*(Post-fix automatic recheck loop nahi lagaya hai taaki aapki API costing $0 rahe jab tak aap khud morning me triage hit na karo!)*
