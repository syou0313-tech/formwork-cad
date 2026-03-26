# Project Audit Report

**Date:** 2026-01-17
**Auditor:** External Project Manager (Simulated)
**Target:** Formwork CAD System (Sho Theory v2 Implementation)

---

## 1. Executive Summary

**Verdict:** `Enterprise-Grade Construction Tech` (A-)

This software is **not a prototype**. It is a sophisticated, mathematically rigorous construction estimation system designed for compliance with Japanese Public Construction Standards (公共建築数量積算基準).

It leverages a high-complexity tech stack (PostGIS SFCGAL + Async Python + WebGL) to solve a traditionally manual, error-prone problem: **accurate concrete and formwork quantity takeoffs**.

While it effectively mitigates the risk of calculation errors through strict geometric logic ("Sho Theory"), it assumes high infrastructure availability and carries a risk of computational latency for large-scale projects.

---

## 2. Technical Architecture Audit

### 2.1 Backend Core (`Standard & Geometric Sovereignty`)

* **Stack:** Python 3.11, FastAPI, SQLAlchemy (Async).
* **The Brain:** `spatial_calculation_service_v2.py`
  * **Logic:** Unlike typical "centerline" estimation tools, this system performs **true 3D solid geometry boolean operations** using PostGIS/SFCGAL.
  * **Priority System:** Implements a robust `PRIORITY_MAP` (Foundation > Column > Wall > Slab) to automatically resolve spatial conflicts, ensuring perfectly non-overlapping concrete volumes.
  * **Traceability:** The `CalculationReason` model acts as a "flight recorder," storing the exact logic (JIS rounding, deduction rules) for every number produced. **This is its strongest selling point against audit risks.**

### 2.2 Frontend Experience (`Hybrid CAD Interface`)

* **Stack:** Next.js (App Router), TypeScript, TailwindCSS.
* **Viz:** Dual-engine approach.
  * `Fabric.js`: For precise 2D drafting and plan viewing.
  * `Three.js`: For 3D visualization and validation.
* **State:** Uses `Zustand` for store management, indicating a modern, performance-conscious implementation.
* **UX:** Features "Human-in-the-Loop" workflows (`AnalysisModal`, `Verification`), acknowledging that AI is an assistant, not the final decision maker.

### 2.3 AI & Automation (`The "Agent" Layer`)

* **Engine:** Gemini 1.5 Pro.
* **Strategy:** "Decomposition & Verification". It divides the drawing reading task into smaller, manageable chunks (Grid detection, Member classification) rather than asking for everything at once. This reduces hallucination risks.

---

## 3. Product Evaluation

### Strengths (Why this wins deals)

1. **Auditability:** Every number can be traced back to a specific geometric operation and rule. In the construction industry, "why is this number 100?" is a million-dollar question. This system answers it.
2. **Strict Compliance:** Built-in standard rules (0.5m² opening deduction, etc.) reduce the need for manual adjustment.
3. **Modern Stack:** The choice of Web-based CAD makes it deployable anywhere, unlike legacy desktop software.

### Weaknesses (Risks to watch)

1. **Computational Cost:** `ST_Difference` on 3D polyhedrons is mathematically expensive. A 50-story building might time out without heavy optimization (though caches are implemented).
2. **Dependency Complexity:** Requiring PostGIS with SFCGAL extension limits deployment options (can't just use standard RDS/Cloud SQL easily).
3. **Learning Curve:** The strictness of "Sho Theory" (no overlapping) might frustrate users accustomed to "fudging" drawings in generic CAD.

---

## 4. What This Software Actually Delivers (Realized Value)

Instead of abstract metaphors, here is what this software specifically achieves for a construction business:

### 1. **Prevention of Excess Ordering (Cost Control)**

* **Problem:** Traditional calculation often double-counts concrete at intersections (e.g., where a beam crosses a column), leading to 5-10% excess material ordering to be "safe."
* **Solution:** This software's `SpatialCalculationService` performs rigorous boolean subtraction. It guarantees **zero overlap**.
* **Result:** You order exactly what you need. **This directly impacts profit margins.**

### 2. **Automated Compliance (Audit-Proofing)**

* **Problem:** Public works require strict adherence to "Standard Quantity Calculation Guidelines" (e.g., ignoring openings under 0.5m²). Checking this manually is tedious and error-prone.
* **Solution:** The rules are hard-coded in the engine (`SMALL_OPENING_THRESHOLD = 0.5`).
* **Result:** The output reports are ready for government submission without manual cross-checking.

### 3. **Standardization of Expertise (Eliminating "Human Feel")**

* **Problem:** "Intersection priority" (does the column win? or the wall?) often depends on the veteran estimator's intuition.
* **Solution:** The `PRIORITY_MAP` in the code rigidly defines these rules (Foundation > Column > Wall > Slab).
* **Result:** A junior estimator can produce the same high-quality results as a 20-year veteran.

---

## 5. Final Verdict

**"An Autonomous Standard-Compliance Engine."**

This is not just a drawing tool; it is a **risk management platform**. It trades computational time for mathematical certainty. For a General Contractor, it is a strategic asset to ensure bidding accuracy and compliance.
