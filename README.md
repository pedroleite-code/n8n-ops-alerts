# n8n Ops Alerts

Two n8n workflows that take the weekly output of a delay-risk model to the people who act on it, with code computing every number, a language model limited to wording, and a person approving any message meant for customers.

**Question:** how can a model's prediction become an automatic action that reaches the people who decide?

**Main result:** both workflows ran end to end on n8n Cloud with 2018 Olist orders replayed on a simulated clock.
- **Flow A** (weekly delay-risk email) processed the ten purchase weeks of the risk file in n8n executions 6 to 15. Every value computed by code matched the input checks. In week 4 the language model put a placeholder in the wrong place, and the email said that 1,649 orders were flagged, "specifically 165 items" (the correct statement is 165 flagged out of 1,649). The text check did not catch it, so the counts were moved out of the model's hands (D3). After that change, the week-4 text is rejected.
- **Flow B** (review survey on delivery) replayed 12,507 real deliveries over 78 delivery days in executions 30 to 107. Every figure in `docs/replay_summary.txt` equals the input checks.

The risk scores come from a model that does not find late orders reliably on these months: PR-AUC 0.0651 against a prevalence of 0.0481, with notices close to random at its operating point. The workflows demonstrate the notification process, not reliable predictions.

## Business problem

The upstream project [`olist-late-delivery-prediction`](https://github.com/pedroleite-code/olist-late-delivery-prediction) publishes a risk score for each delivered order of its test months (purchases of July and August 2018). A score in a CSV file changes nothing until someone sees it and acts. This project builds the step between the score and the action, for two decisions:

1. **Which customers get a proactive notice this week?** Flow A sends the operations team the week's highest-risk orders and, after a person approves, prepares one notice per order.
2. **When is the review survey sent?** The analysis in [`olist-logistics-analysis`](https://github.com/pedroleite-code/olist-logistics-analysis) found that for 74.5% of the reviewed late orders the survey was created before the order arrived (whether those reviews were also answered before delivery was not checked), and that reviewed late orders average 2.27 out of 5 against 4.29 for the others. Flow B creates the survey only from a real delivery event and never uses the model.

## Data

| Input | Source | Used for |
| --- | --- | --- |
| `test_risk_scores.csv` (1,413,591 bytes) | Release `v1.0` of [`olist-late-delivery-prediction`](https://github.com/pedroleite-code/olist-late-delivery-prediction/releases/tag/v1.0) | Flow A: order, purchase week, customer state, risk score, weekly risk percentile. No outcome column. |
| `orders.csv` in `olist_processed_csv.zip` (18,290,809 bytes) | Release `v1.0` of [`olist-logistics-analysis`](https://github.com/pedroleite-code/olist-logistics-analysis/releases/tag/v1.0) | Flow B: the real delivery time (`delivered_ts`) of the same orders. |

- `scripts/check_inputs.py` downloads both files and checks their size and SHA-256 (report in `docs/input_checks.txt`); the replay script checks them again before use. Flow A downloads the risk file itself at each run and checks its header and row count, not its hash. The files are not committed.
- **Scope:** 12,507 orders purchased from 2018-07-01 to 2018-08-29, in 10 purchase weeks. The first and last weeks are partial (156 and 116 orders).
- **Flagged orders (flow A):** 1,255 orders with a weekly risk percentile above 0.9, from 12 to 201 per week.
- **Deliveries (flow B):** all 12,507 orders match `orders.csv` and have a delivery time, from 2018-07-03 to 2018-10-02, on 78 distinct days (largest day: 445 deliveries).
- **Data limitations:** the risk file holds only orders that were later delivered (an upstream scope choice), so orders never delivered are absent from both flows. The data has no customer names or contacts.
- **Source data:** [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), CC BY-NC-SA 4.0.

## Approach

### Flow A: proactive delay notice

`Schedule Trigger` → `Download risk file` → `Select week` → `Prepare facts` → `Draft text (Gemini)` → `Check and fill` → `Build email` → `Send an Email` → `Advance cursor` → `Ask approval` → `If approved?` → `Build notices` → `Send notices`

- **Simulated clock:** each scheduled run processes the next purchase week, using a cursor kept in the workflow's static data. The cursor advances only after the email is sent (D1). Manual test runs always process week 4 and never move the cursor (D3).
- **Selection:** orders with a weekly risk percentile above 0.9, the capacity rule of the upstream model (D1).
- **Code computes, the model writes (D1 to D3):**
  - a code node computes every number; the email opens with a fixed sentence written by code (week, dates, orders placed, orders flagged);
  - the model (Gemini 3.5 Flash-Lite, free tier) writes one paragraph on states and a recommendation, and writes every value as a placeholder such as `{{top_states_list}}`. The facts it receives are the top states with their counts and, without a tie, the leading state with its share written "x of y", where y is the week's flagged total (D2, D3 correction);
  - a code check rejects the text if it has a digit, an unknown, missing or repeated placeholder, a state other than the week's leading one, or a word from a fixed list of number words, comparatives, predictive and causal words. A rejected text is replaced by a fixed template, and each email states whether its text passed;
  - only then does code fill the placeholders; the model-quality sentence and the CSV of flagged orders are also written by code.
- **Human approval (D4):** after the weekly email, the workflow asks for approval (n8n "send and wait"). Only after approval does code build one notice per flagged order from a fixed template. The notice says the order is being watched and that the review request comes only after delivery; it does not say the order will be late. A declined request ends the run with no notices.

### Flow B: review survey on delivery

`Webhook` (header authentication) → `Check payload` → `Valid payload?` → `Build surveys` → `Last day?` → `Send summary` (last day only) → `Respond accepted`; invalid payloads → `Respond rejected` (HTTP 422)

- **Replay script** (`scripts/replay_deliveries.py`, standard library only): groups the orders of the risk file by their real delivery date and calls the webhook once per delivery day, in date order, waiting for each response. Each delivery in the payload carries only `order_id` and `delivered_ts`, next to the day's date and its position in the replay (D5).
- **Flow:** rejects a whole call if the date is invalid, the day counter is invalid, the list is empty, an order id is missing or appears twice, or a delivery falls on another day; otherwise it creates one survey record per order with `survey_at` equal to `delivered_ts` and returns them. It keeps no state between calls and does not email customers, since the data has no contacts (D5).
- **Log and reconciliation:** the script logs each accepted day in `data/` (ignored by Git), skips days already logged, stops without logging on any error, and writes `docs/replay_summary.txt`, which compares the log with the input-check figures copied into the script.

### Secrets

The Gmail app password, the Gemini key and the webhook token live only in the n8n credential store; the webhook URL and token for the script live only in `.env`. `.env`, raw n8n exports and downloaded data are ignored by Git. Before each commit, the exported workflow JSON is checked for keys, passwords and URLs with tokens, and email addresses and credential, webhook and instance identifiers are removed (D1).

### Repository structure

```
├── .claude/agents/
│   └── code-reviewer.md      review instructions used with an AI assistant
├── docs/
│   ├── decisions.md          decisions D1 to D5; entries and notes written after a result say so
│   ├── input_checks.txt      sizes, hashes and counts of the inputs
│   ├── replay_summary.txt    flow B totals compared with the input checks
│   └── images/               screenshots
├── scripts/
│   ├── check_inputs.py       downloads and verifies the inputs, writes input_checks.txt
│   └── replay_deliveries.py  replays the delivery days to the flow B webhook
├── workflows/
│   ├── flow_a_proactive_notice.json
│   └── flow_b_review_survey.json
├── .env.example              names of the variables the replay script reads
├── .gitignore
├── LICENSE
└── README.md
```

### Use of AI assistance

The work was done with an AI assistant. It wrote the code of the n8n code nodes and the two scripts, and tested the code nodes outside n8n before use. The author built both workflows in the n8n editor, ran every script and every replay, and made every commit. One test run (n8n execution 29, an invalid payload for flow B) was started by the assistant through the n8n connector. This README follows the `readme-writer` instruction file of the [upstream repository](https://github.com/pedroleite-code/olist-logistics-analysis/tree/v1.0/.claude/agents). Before release, a separate AI agent with read-only access to a copy of the repository and no other context recomputed the figures from the input files and checked the text against the workflow code; its findings were corrected before publication. The final review of the workflows, scripts and repository hygiene followed `.claude/agents/code-reviewer.md`.

## Key findings

**1. A yes-or-no text check cannot tell whether a placeholder stands in the right place.** In the scheduled run of the ten weeks, every number computed by code matched the input checks and every text passed the check. In week 4 (1,649 orders, 165 flagged) the model wrote "the risk model flagged {{n_orders}} of them, specifically {{n_flagged}} items", and the email reported 1,649 flagged orders. The counts now go in a fixed sentence written by code, the model receives only the state facts, and a placeholder used twice is rejected; the week-4 text is now rejected (D3). One state fact, the leading state's share ("61 of 165"), still contains the flagged total, and in a later run of week 4 the model wrote "accounts for 61 of 165 of all flagged orders", which passed the check (D3 correction). *Recommendation:* keep the main numbers of an automated message out of the language model's text, and treat any remaining model sentence as unverified wording.

**2. Customer notices go out only after a person approves them, from a fixed template.** In the test of week 4, approving the request produced 165 notices in one CSV (n8n execution 24); declining it ended the run with no notices (execution 25) (D4). *Recommendation:* with a model whose notices are close to random at its operating point, send a notice that says the order is being watched, never one that promises a delay, and keep the approval step.

**3. A weekly list reaches some orders after they are delivered.** Of the 1,255 flagged orders, 65 were delivered before the Monday after their purchase week, when flow A sends the list; none of these 65 was late. *Recommendation:* before a notice is sent, check the order's delivery status, or run the selection more often than once a week.

**4. Surveys follow delivery events, not predictions.** Flow B created 12,507 survey records from 78 delivery days, with `survey_at` equal to the real delivery time, so no survey in the replay is dated before its delivery (this holds by design), and every figure in the replay summary equals the input checks. A call with a wrong token was refused with HTTP 403, and a payload dated 2018-02-30 was rejected (D5). *Recommendation:* trigger the review request from the delivery event in the order system, so that a late order is never asked for a review before it arrives.

<details>
<summary>Sources of the numbers</summary>

A decision number names the decision that defines the figure or records the result.

| Number | Source |
| --- | --- |
| PR-AUC 0.0651, prevalence 0.0481, notices close to random at the operating point | D1; [`olist-late-delivery-prediction` README](https://github.com/pedroleite-code/olist-late-delivery-prediction#key-findings), finding 1 |
| 74.5% surveyed before delivery; 2.27 and 4.29 average scores | [`olist-logistics-analysis` README](https://github.com/pedroleite-code/olist-logistics-analysis#key-findings) (its D5, D24) |
| Input sizes, 12,507 orders, purchase dates, 10 weeks, 156 and 116, 1,255 flagged, 12 to 201 per week, 1,649 and 165 in week 4 | `docs/input_checks.txt` |
| 65 flagged orders delivered before the Monday, 0 late | `docs/input_checks.txt` |
| 78 delivery days, 2018-07-03 to 2018-10-02, 445 on the largest day | `docs/input_checks.txt`, `docs/replay_summary.txt` |
| Executions 6 to 15, week 4 in execution 9, the week-4 sentence | D3 |
| "61 of 165" in the later week-4 run | D3 (correction), `docs/images/flow_a_weekly_email.png` |
| Executions 24 and 25, 165 notices | D4 (test note) |
| Executions 29 and 30 to 107, HTTP 403, payload dated 2018-02-30, 12,507 surveys | D5 (note), `docs/replay_summary.txt` |
| Gemini 3.5 Flash-Lite | D2 (note), `workflows/flow_a_proactive_notice.json` |

</details>

## Screenshots

| | |
| --- | --- |
| Flow A in the n8n editor | ![Flow A](docs/images/flow_a_canvas.png) |
| Weekly email of flow A (week 4, after D3; the sentence "61 of 165 of all flagged orders" is discussed in finding 1) | ![Weekly email](docs/images/flow_a_weekly_email.png) |
| Approval request | ![Approval request](docs/images/flow_a_approval_request.png) |
| Customer notices after approval (execution 24; the n8n footer was turned off after this run) | ![Customer notices](docs/images/flow_a_notices_email.png) |
| Flow B in the n8n editor | ![Flow B](docs/images/flow_b_canvas.png) |
| Summary email on the last replay day | ![Flow B summary email](docs/images/flow_b_summary_email.png) |
| Flow B executions during the replay | ![Executions](docs/images/flow_b_executions.png) |

Email addresses are hidden in the screenshots.

## How to reproduce

**Requirements:** Python 3 (standard library only) and an n8n instance (this project used n8n Cloud). Accounts: a Gmail account with an app password for SMTP and a Gemini API key.

1. **Check the inputs:** from the repository root, `python scripts/check_inputs.py`. It downloads both files to `data/raw/`, verifies size and SHA-256, and writes `docs/input_checks.txt`.
2. **Import the workflows** from `workflows/` into n8n and create three credentials: SMTP (`Gmail SMTP`), Google Gemini (`Gemini API`) and Header Auth (`Flow B token`, header name `X-Flow-B-Token`, value: a random token). In every email node, replace `you@example.com` with your address.
3. **Flow A:** a manual run processes week 4. Once published, the schedule runs every Monday at 08:00 and processes one week per run, starting from week 1 in a freshly imported workflow; after week 10 it stops sending. The demonstration used a shortened interval so the ten weeks ran on one day (D1, D3).
4. **Flow B:**
   1. copy `.env.example` to `.env` and fill in `N8N_FLOW_B_WEBHOOK_URL` (the production URL of the webhook) and `N8N_FLOW_B_TOKEN` (the same token as the credential);
   2. `python scripts/replay_deliveries.py --dry-run` builds every payload and compares the counts with the input checks, without calling n8n;
   3. optional test before publishing: click "Execute workflow" in n8n, then `python scripts/replay_deliveries.py --test --day-index 1` (one day to the test URL, written to a separate log);
   4. publish the workflow and run `python scripts/replay_deliveries.py` (or `--days N` to send only the next N days); unpublish it afterwards.

## Limitations and next steps

**Limitations**

- The risk model is close to random on these months, so most notices would reach orders that arrive on time.
- The check of the model's text cannot tell whether a placeholder stands in the right place within a sentence. The opening sentence with the counts is always written by code, but the leading state's share still contains the flagged total, so the worst case is a wrong sentence about states that repeats that total (finding 1).
- Some notices would reach orders already delivered (finding 3), and orders never delivered are absent from the risk file.
- The notices go to the operations inbox, not to customers: the data has no contacts.
- The free tier of the Gemini API may use inputs and outputs to improve the provider's products. Only aggregated, public Olist data is sent: the states with their numbers of flagged orders.
- Flow B creates survey records and returns them to the script; it does not send them, since the data has no customer contacts. Days without deliveries produce no call, so the replay is a sequence of delivery days, not a calendar; `survey_at` equals the delivery time, with no waiting time added (the data holds none); the flow keeps no record of its own, and the survey log lives on the machine that ran the script.
- The data is from 2018, replayed with a simulated clock. The workflows ran on an n8n Cloud trial and are kept here as exported JSON.

**Next steps**

- Check the delivery status of each order before its notice is built.
- Store each survey in a database instead of the script's local log, so that the flow itself refuses a repeated delivery.
- Connect flow A to a risk model that beats its references over several consecutive periods.

## License

- **Code** (scripts, the code inside the workflow files): [MIT License](LICENSE).
- **Data and data-derived content** (`docs/input_checks.txt`, `docs/replay_summary.txt`, the screenshots and the figures in this README and in `docs/decisions.md`): [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), the license of the source data, with attribution to Olist. The input files are downloaded at run time and not redistributed here.

## Author and contact

Pedro Leite de Souza

- LinkedIn: [linkedin.com/in/pedroleitedesouza1004](https://www.linkedin.com/in/pedroleitedesouza1004/)
- GitHub: [github.com/pedroleite-code](https://github.com/pedroleite-code)
