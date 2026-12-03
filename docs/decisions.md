# Decisions

Decisions are written and committed before the results they govern. Each entry says what was decided, why, and what it changes.

## D1. Scope, inputs, the two workflows and the rules for the language model

- **Question:** how can a model's prediction become an automatic action that reaches the people who decide? The project shows the automation; it does not offer a reliable risk model.
- **Inputs (downloaded from the public release links, not committed; flow A downloads the risk file at each run, and the scripts download both files):**
  - `test_risk_scores.csv` from release `v1.0` of `olist-late-delivery-prediction` (1,413,591 bytes, SHA-256 `cc80b93a219be8d43c47ceea08f2a9fa721a7e458e5d836c7681f4472c0219bf`, upstream D9): test orders of July and August 2018 with `order_id`, `purchase_ts`, `purchase_week` (Monday of the purchase week), `customer_state`, `risk_score`, `notified_fixed_cutoff` and `weekly_risk_percentile`. It has no outcome column.
  - `orders.csv` from `olist_processed_csv.zip`, release `v1.0` of `olist-logistics-analysis` (upstream D26), used only for the real delivery time (`delivered_ts`) of the same orders.
  - Before any workflow is built, a check script downloads both files, verifies size and SHA-256, and reports the counts this project cites (orders, matches by `order_id`, weeks, flagged orders per week, delivery days). No count is cited before that check runs.
- **Model quality, stated in every output that shows a risk score:** on the upstream test set, PR-AUC 0.0651 against a prevalence of 0.0481, with recall close to random notices (upstream D8 and D9). The workflows demonstrate the notification process, not reliable predictions.
- **Flow A, proactive delay notice:**
  - Trigger: schedule. Each execution processes one purchase week of the risk file, in order, using a cursor kept in the workflow's static data. The production schedule is weekly; for the demonstration, the interval is shortened so the ten weeks run within the trial period, and the README says so.
  - Selection: the capacity rule of the upstream model, orders with `weekly_risk_percentile` above 0.9 in the processed week. The first and last weeks are partial and are processed as they are in the file.
  - Flow A never reads delivery dates or any column that exists only after the purchase.
  - Output: one email per execution (Gmail over SMTP with an app password) with a short summary and the list of selected orders as a CSV attachment built by code.
- **Flow B, review survey triggered by delivery:**
  - Rule: the review survey is sent only after the real delivery, never before and never from the prediction. Flow B does not use the model.
  - Trigger: webhook. A Python replay script reads the real delivery times of the orders in the risk file and calls the webhook once per delivery day, in date order, with the orders delivered that day (one execution per day, to fit the trial's execution limit).
  - The payload carries only `order_id` and `delivered_ts`. Lateness, review scores and the estimated date are never sent.
  - Flow B does not email one message per order. Each execution returns the list of surveys it would trigger, and the replay script writes them to a log.
- **Language model (Gemini API, free tier):**
  - A code node computes every number and builds a JSON with the week, the counts, the top states with their counts and the fixed model-quality sentence.
  - The model receives the JSON and writes the text with placeholders only (for example `{{n_flagged}}`, `{{top_state_1}}`). The prompt forbids digits, calculations, comparisons and causal wording.
  - A check node rejects the text if it contains any digit, any placeholder that is not in the JSON, or any word from a fixed list of number words, quantifiers and comparatives. A rejected text is replaced by a fixed template with the same placeholders, and the rejection is logged.
  - Only after the check does code replace the placeholders with the values. Every number in an email therefore comes from the code node. The model-quality sentence is fixed text from code, never generated.
  - Free-tier inputs and outputs may be used by the provider to improve its products. Only aggregated, public and anonymized Olist data is sent, and the README states this.
- **Secrets:** the Gemini key and the Gmail app password live only in the n8n credential store. The flow B webhook URL lives only in `.env`. `.env` and raw exports are ignored by Git from the first commit. The exported workflow JSON is checked for keys, passwords and URLs with tokens before each commit, and email addresses and credential, webhook and instance identifiers are removed from it.
- **Limitations declared now:**
  - The risk file holds only orders that were later delivered (an upstream scope choice), so each week's population excludes orders never delivered.
  - Flow A runs after the purchase week closes, so some notices would reach orders already delivered. The count, and whether any of them was late, is reported by the check script.
  - The data is from 2018 and is replayed with a simulated clock.
  - n8n Cloud runs on a 14-day trial; the workflows are kept as exported JSON in this repository.
- **License:** the data files are derived from the Olist dataset and carry CC BY-NC-SA 4.0. They are downloaded at run time and not redistributed here.
- **Edit (2026-12-03, after an independent review):** planning labels were removed from the flow A and flow B headings, the sentence on what to do if flow B were not built was removed (flow B was built, D5), the inputs line now says which step downloads each file, and the secrets line lists everything removed from the exported JSON. No rule changed.

## D2. The language model sees the week's values; a code check limits what it may write

- **Decision:** this entry replaces the D1 rule that the model receives only placeholder names. A code node (`Prepare facts`) computes the week's facts and builds the prompt. Each fact has a placeholder, a meaning and its value: week, dates, orders, flagged orders, number of states, the five states with the most flagged orders and, when there is no tie for first place, the leading state's name and its count out of all flagged orders (written as "x of y"). The model sees the values for context but must write every value as its placeholder.
- **What the model may add:** one sentence naming the state with the largest number of flagged orders. It may not compare weeks, because the capacity rule flags a tenth of each week's orders, so the weekly count of flagged orders follows order volume and carries no signal. It may not predict delays or describe causes, and it may not call the leading state a concentration.
- **Check (code node `Check and fill`):** the text is rejected, and the fixed template is used, if it is empty, misses a required placeholder, uses an unknown placeholder, contains a digit, names any state other than the leading one outside the placeholders (by code or by name, with or without accents; any state at all when there is a tie), or uses a word from a fixed list of number words, quantifiers, comparatives, predictive and causal words. Only after the check does code replace the placeholders, so every number in the email still comes from code. Each email states whether the text passed or was replaced.
- **Reason:** with the values in view the model can write a summary that fits the week, which shows a language model working on real data under limits that code can verify. Every limit is a yes-or-no test on the text; no rule depends on judging what a sentence means.
- **Timing:** written before any run of the language model. The check was tested before use on hand-written texts (valid texts, a digit, banned words, a state outside the rule, a tie, an unknown placeholder, a missing placeholder, an empty text).
- **Model:** a Gemini Flash model on the free tier; the model name is the one saved in the exported workflow JSON.
- **Note (2026-12-03, after the first run):** the model is Gemini 3.5 Flash-Lite. Gemini 3.5 Flash was tried first and returned a demand error before producing any text, so the choice did not depend on any output. In n8n the call is a Basic LLM Chain with the Google Gemini Chat Model, because the node version available offered no direct "message a model" action.

## D3. Order counts move to a fixed sentence; the model may use each placeholder once

- **What happened:** in the scheduled run of 2026-12-03 (ten weeks, n8n executions 6 to 15), every number computed by code matched `docs/input_checks.txt` and every text passed the D2 check. In week 4 (execution 9) the model wrote "the risk model flagged {{n_orders}} of them, specifically {{n_flagged}} items", and the email said that 1,649 orders were flagged, "specifically 165 items". The correct statement is 165 flagged out of 1,649. The values were right; the model put a placeholder in the wrong place, which the D2 check cannot detect. The email was sent as written and is kept as evidence of the limitation.
- **Decision:** code writes the opening sentence with the week, the dates, the orders placed and the orders flagged, and the model no longer receives those values or their placeholders. The model receives only the state facts (`top_states_list` and, without a tie, `top_state_name` and `top_state_share`) and writes the paragraph on states and the recommendation. The check also rejects any placeholder used more than once. The fixed template keeps the same opening sentence.
- **Reason:** the counts are the main facts of the email, so they leave the model's hands. Giving the model fewer numbers leaves fewer places to swap one for another.
- **Limit that remains:** the check still cannot tell whether a placeholder stands in the right place within a sentence; the worst case is now a wrong sentence about states, never about the counts.
- **Timing:** written after the run, because of its result. The ten weekly emails are not re-sent. The new check was tested on the text of execution 9, which it rejects, and on hand-written texts before use.
- **Retest (2026-12-03):** manual test runs now process a fixed test week (week 4) and never use the saved cursor, which the scheduled run left at the end of the ten weeks. In two manual runs of week 4 the model's new text passed the check; with the text of execution 9 pinned as the model's output, the check rejected it ("unknown placeholder") and the email used the fixed template with the code-written opening sentence. Scheduled runs still use the cursor, so publishing the workflow again sends nothing until the cursor is reset.
- **Correction (2026-12-03, after an independent review):** the decision above says the model no longer receives the orders flagged. It still does: the state fact `top_state_share` is written "x of y", where y is the week's flagged total (D2). The opening sentence with the counts is always written by code, but the model can place the flagged total inside its sentence about states, so the "Limit that remains" above should read: the worst case is a wrong sentence about states, which can repeat the flagged total. In a manual run of week 4 after this decision, the model wrote "accounts for 61 of 165 of all flagged orders", which passed the check (screenshot in `docs/images/flow_a_weekly_email.png`). The workflow is not changed; the README states the limitation.

## D4. Customer notices are built by code and sent only after a person approves them

- **Decision:** flow A gains a second stage. After the weekly email, the workflow advances the cursor and sends an approval request (n8n "send and wait for response", approve or decline). Only after approval does a code node build one notice per flagged order from a fixed template and send them in a single email, as a CSV attachment, to the operations inbox. A declined request ends the run with no notices.
- **What triggers the notices:** the list of flagged orders computed by code. The text of the weekly email, which the language model writes in part, is never parsed to trigger anything.
- **Notice text:** fixed and written by code, never by the language model. It does not say that the order will be late: it says the order is being watched, that the customer will be told if the delivery date changes, and that the review request comes only after delivery. On its test months the upstream model is close to random notices at its operating point, and at its fixed cutoff 5.27% of the notified orders were late (upstream README, finding 1), so a notice that promised a delay would be false for most customers.
- **Simulation:** the Olist data has no customer names or contacts, so the notices go to the operations inbox, not to customers; the email and the README say so.
- **Order of steps:** the cursor advances before the approval request, so a pending or declined approval never blocks or repeats the next weekly list.
- **Timing:** written before building the second stage.
- **Test (2026-12-03, written after the test):** in manual runs of week 4, approving the request (n8n execution 24) produced one email with 165 notices in the attached CSV; declining it (execution 25) ended the run at `Not approved`, with no notices.
- **Edit (2026-12-03, after an independent review):** the reason in "Notice text" now cites the upstream precision at the fixed cutoff; it cited recall before. No rule changed.

## D5. Flow B: review surveys triggered by the replayed delivery events

- **Decision:** flow B is built as designed in D1, with the rules below. It uses no model; the only event that creates a review survey is a real delivery.
- **Trigger and access:** an n8n Webhook node (POST) protected by header authentication. The token is stored in an n8n credential and in `.env` (`N8N_FLOW_B_TOKEN`), and the replay script sends it in a request header. n8n refuses calls without the token. The workflow is published only while the replay runs and is unpublished afterwards.
- **Payload, one call per delivery day:** `day_index`, `n_days`, `delivery_day` and `deliveries`, a list of `order_id` and `delivered_ts`. Lateness, review scores, the estimated delivery date and the risk score are never sent.
- **Checks in the flow:** a call is rejected as a whole, with the reason in the response and no survey recorded, if `delivery_day` is not a valid date, `deliveries` is empty, an `order_id` appears twice, or any `delivered_ts` falls on a different day than `delivery_day`.
- **Survey rule:** one survey per delivered order, with `survey_at` equal to `delivered_ts`. No waiting time is added, because the data holds none.
- **Response and state:** each execution returns its surveys (`order_id`, `delivered_ts`, `survey_at`) and its counts. The flow keeps no state between executions.
- **Email:** only the call with `day_index` equal to `n_days` sends an email to the operations inbox, with that day's counts and a statement that the replay has finished. Totals over all days come from the replay script, not from the flow.
- **Replay script (`scripts/replay_deliveries.py`, standard library only):**
  - verifies size and SHA-256 of both inputs in `data/raw/` (D1);
  - takes the `order_id` values of the risk file and their `delivered_ts` from `orders.csv`, and groups them by delivery date;
  - calls the webhook one day at a time, in date order, and waits for each response before the next call;
  - `--dry-run` builds every payload and prints the counts without calling the webhook; `--days N` sends only the next N pending days, for tests;
  - writes each accepted day to a log in `data/` (ignored by Git) and skips days already in the log, so a repeated run sends nothing twice; on an HTTP error or a rejected call it stops without logging that day;
  - writes `docs/replay_summary.txt`, which compares the logged totals with `docs/input_checks.txt` (orders, delivery days, first and last day, largest day).
- **Limitations declared now:** days without deliveries produce no call, so the replay is a sequence of delivery days, not a calendar. Only orders in the risk file are replayed (the scope of D1). Flow B and flow A share no state; flow B is what enforces the rule, stated in the D4 notice, that the review request comes only after delivery.
- **Timing:** written before building flow B.
- **Note (2026-12-03, written after the replay):** the flow also rejects a call whose `day_index` or `n_days` is not a whole number with `day_index` between 1 and `n_days` (the counter decides the summary email), or that has an empty `order_id`. The script gained `--test`, which sends one day to the n8n test URL and writes to a separate log, so the workflow was tested before it was published. Tests: execution 26 stopped at the response node (invalid JSON in the response body, fixed); executions 27 and 28 accepted days 1 and 78 on the test URL, and the summary email arrived; execution 29, run through the n8n connector, rejected a payload dated 2018-02-30; a call with a wrong token was refused with HTTP 403. The replay ran in executions 30 to 107, all successful, and `docs/replay_summary.txt` shows every figure equal to `docs/input_checks.txt`.
