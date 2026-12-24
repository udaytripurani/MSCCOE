# MSCCOE — Complete MILP Mathematical Formulation

Version: `1.0` · Implementation: [`milp_model.py`](../backend/app/optimizer/milp_model.py) · Solver: **HiGHS** (via Pyomo `appsi_highs`)

## 1. Sets and Indices

| Symbol | Meaning |
| --- | --- |
| $T = \{1, \dots, H\}$ | Daily rolling planning horizon (default $H = 90$ days; day $t$ maps to `planning_date + (t - 1) days`) |
| $I$ | Set of active construction projects |
| $M_i$ | Milestones belonging to project $i \in I$; $M_i^{\text{mand}} \subseteq M_i$ are mandatory for handover |
| $E_i$ | Directed dependency edges $(m, n, \tau_{mn}, p_{mn})$ with type $\tau_{mn} \in \{\text{FS}, \text{SS}, \text{FF}, \text{SF}\}$ and lag $p_{mn} \ge 0$ |
| $R$ | Shared contractor, crew, and equipment resource types |
| $\Omega$ | Cash scenarios: `conservative`, `base`, `optimistic` |

## 2. Parameters

All monetary quantities are scaled internally by `MONEY_SCALE = 1e5` (₹1 Lakh) for numerical conditioning inside HiGHS.

| Symbol | Definition |
| --- | --- |
| $C_0$ | Opening available cash across active, unrestricted bank accounts (plus optional what-if $\Delta C_0$) |
| $I_{t,\omega}$ | Expected cash receipts on day $t$ in scenario $\omega$ (strictly excluding `received` or linked transactions) |
| $O_t$ | Mandatory unpaid contractual payment obligations due on day $t$ (strictly excluding `included_in_milestone_cost = 1`) |
| $S_t$ | Total mandatory site-preservation, safety & security expenditure on day $t$ |
| $R_{\min}$ | Minimum operating cash reserve required on every day |
| $K_{im}$ | Remaining estimated cost to complete milestone $(i, m)$ |
| $d_{im}$ | Remaining duration (workdays) of milestone $(i, m)$ |
| $g_{imk}$ | Daily expenditure fraction $k \in \{0, \dots, d_{im}-1\}$ after milestone start ($\sum_k g_{imk} = 1$) |
| $F_{im}$ | Fixed mobilization / start cost of milestone $(i, m)$ |
| $q_{imr}$ | Daily usage of shared resource $r$ while milestone $(i, m)$ executes |
| $Q_{rt}$ | Available capacity of resource $r$ on day $t$ |
| $U_i$ | Avoidable interruption / suspension cost for project $i$ |

## 3. Decision Variables (Sparse Implied-Integrality Formulation)

| Variable | Domain | Meaning |
| --- | --- | --- |
| $z_{imt}$ | $\{0, 1\}$ | `1` if milestone $(i, m)$ starts on day $t$ |
| $s_{imt}$ | $[0, 1]$ | Cumulative start indicator: `1` if milestone $(i, m)$ has started by day $t$ |
| $y_{imt}$ | $[0, 1]$ | Cumulative completion indicator: `1` if milestone $(i, m)$ is complete by end of day $t$ |
| $h_{it}$ | $\{0, 1\}$ | `1` if project $i$ reaches formal handover on day $t$ |
| $H_{it}$ | $[0, 1]$ | Cumulative handover indicator: `1` if project $i$ has handed over by day $t$ |
| $v_i$ | $\{0, 1\}$ | `1` if project $i$ is interrupted/paused (neither handed over nor actively started) |
| $B_t$ | $\mathbb{R}$ | Closing available cash balance at end of day $t$ (in ₹ Lakhs) |

Because $z_{imt}$ and $h_{it}$ are binary, the recursive equations below enforce exact integrality on $s_{imt}$, $y_{imt}$, and $H_{it}$ while reducing binary variable count by >65%.

## 4. Constraints

### 4.1 Milestone Start & Completion (Sparse Recursion)

For each schedulable milestone $(i, m)$:

$$s_{im,1} = z_{im,1}, \qquad s_{imt} = s_{im,t-1} + z_{imt} \quad \forall t \in \{2,\dots,H\}, \qquad s_{im,H} \le 1$$

For $d_{im} > 0$:

$$y_{imt} = \begin{cases} 0 & t - d_{im} + 1 < 1 \\ z_{im,1} & t - d_{im} + 1 = 1 \\ y_{im,t-1} + z_{im,t-d_{im}+1} & t - d_{im} + 1 > 1 \end{cases}$$

For $d_{im} = 0$: $y_{imt} = s_{imt}$.

Boundary conditions:
- **Completed** milestones: $z_{imt} = 0,\; s_{imt} = 1,\; y_{imt} = 1$.
- **Blocked** milestones or **paused** projects: $z_{imt} = 0,\; s_{imt} = 0,\; y_{imt} = 0$.
- **In-progress** milestones: fixed start at $t = 1$ with remaining duration $d_{im}^{\text{rem}}$.
- **Locked** milestones: $z_{im,t_{\text{lock}}} = 1$.

### 4.2 Precedence Dependencies (FS / SS / FF / SF)

With lag $p_{mn}$ and $t' = t - p_{mn}$:
- **Finish-to-Start (FS):** $s_{int} \le y_{im,t - 1 - p_{mn}}$ (0 if $t - 1 - p_{mn} < 1$) — successor starts the day after predecessor finishes plus lag.
- **Start-to-Start (SS):** $s_{int} \le s_{im,t'}$
- **Finish-to-Finish (FF):** $y_{int} \le y_{im,t'}$
- **Start-to-Finish (SF):** $y_{int} \le s_{im,t'}$

### 4.3 Shared Resource Capacity

$$\sum_{i \in I} \sum_{m \in M_i} \sum_{\tau = \max(1, t - d_{im} + 1)}^{t} q_{imr} z_{im\tau} \le Q_{rt} \quad \forall r \in R,\; t \in T$$

### 4.4 Handover Readiness & Statutory Gates

$$H_{i,1} = h_{i,1}, \qquad H_{it} = H_{i,t-1} + h_{it}, \qquad H_{i,H} \le 1$$

$$H_{it} \le y_{imt} \quad \forall m \in M_i^{\text{mand}},\; t \in T$$

If project $i$ has any unverified mandatory handover requirement not linked to a schedulable milestone (or is paused), $H_{i,H} = 0$.

### 4.5 Cash Balance & Minimum Reserve

$$B_0 = C_0, \qquad B_t = B_{t-1} + I_{t,\omega} - O_t - S_t - \sum_{i,m} \left( F_{im} z_{imt} + \sum_{\tau \le t} K_{im} g_{im,t-\tau} z_{im\tau} \right)$$

$$B_t \ge R_{\min} \quad \forall t \in T$$

### 4.6 Project Interruption Linkage & Linearized Schedule Continuity

$$v_i \ge 1 - H_{i,H} - \sum_{m \in M_i^{\text{active}}} s_{im,H}$$

For a previous approved plan start $z_{imt}^{\text{prev}} \in \{0,1\}$ (with start day $t_{im}^{\text{prev}}$):

$$\sum_{t \in T} \left|z_{imt} - z_{imt}^{\text{prev}}\right| = \left(1 - z_{im,t_{im}^{\text{prev}}}\right) + \sum_{t \neq t_{im}^{\text{prev}}} z_{imt}$$

## 5. Strict 4-Stage Lexicographic Optimization

1. **Priority 1 — Maximum Handovers:** $\max Z_1 = \sum_{i \in I} H_{i,H}$ (fixes $\sum H_{i,H} \ge Z_1^* - 10^{-4}$).
2. **Priority 2 — Earliest Handovers:** $\min Z_2 = \sum_{i \in I} \sum_{t=1}^H t \cdot h_{it}$ (fixes $Z_2 \le Z_2^* + 0.05$).
3. **Priority 3 — Minimum Disruption & Mobilization:** $\min Z_3 = \sum_i U_i v_i + \sum_{i,m} F_{im} s_{im,H}$.
4. **Priority 4 — Schedule Continuity & Tie-Break:** $\min Z_4 = \sum |z_{imt} - z_{imt}^{\text{prev}}| + 10^{-4} \sum t \cdot z_{imt}$.

Every returned solution passes an independent pure-Python feasibility verifier ([`validator.py`](../backend/app/optimizer/validator.py)) before recommendations are persisted.
