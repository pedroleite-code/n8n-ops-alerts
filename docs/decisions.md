# Decisions

Decisions are written and committed before the results they govern. Each entry says what was decided, why, and what it changes.

## D1. Scope, inputs, the two workflows and the rules for the language model

- **Question:** how can a model's prediction become an automatic action that reaches the people who decide? The project shows the automation; it does not offer a reliable risk model.
- **Inputs (downloaded by the workflows from the public release links, not committed):**
  - `test_risk_scores.csv` from release `v1.0` of `olist-late-delivery-prediction` (1,413,591 bytes, SHA-256 `cc80b93a219be8d43c47ceea08f2a9fa721a7e458e5d836c7681f4472c0219bf`, upstream D9): test orders of July and August 2018 with `order_id`, `purchase_ts`, `purchase_week` (Monday of the purchase week), `customer_state`, `risk_score`, `notified_fixed_cutoff` and `weekly_risk_percentile`. It has no outcome column.
  - `orders.csv` from `olist_processed_csv.zip`, release `v1.0` of `olist-logistics-analysis` (upstream D26), used only for the real delivery time (`delivered_ts`) of the same orders.
  - Before any workflow is built, a check script downloads both files, verifies size and SHA-256, and reports the counts this project cites (orders, matches by `order_id`, weeks, flagged orders per week, delivery days). No count is cited before that check runs.
- **Model quality, stated in every output that shows a risk score:** on the upstream test set, PR-AUC 0.0651 against a prevalence of 0.0481, with recall close to random notices (upstream D8 and D9). The workflows demonstrate the notification process, not reliable predictions.
- **Flow A, proactive delay notice (minimum deliverable):**
  - Trigger: schedule. Each execution processes one purchase week of the risk file, in order, using a cursor kept in the workflow's static data. The production schedule is weekly; for the demonstration, the interval is shortened so the ten weeks run within the trial period, and the README says so.
  - Selection: the capacity rule of the upstream model, orders with `weekly_risk_percentile` above 0.9 in the processed week. The first and last weeks are partial and are processed as they are in the file.
  - Flow A never reads delivery dates or any column that exists only after the purchase.
  - Output: one email per execution (Gmail over SMTP with an app password) with a short summary and the list of selected orders as a CSV attachment built by code.
- **Flow B, review survey triggered by delivery (first extension):**
  - Rule: the review survey is sent only after the real delivery, never before and never from the prediction. Flow B does not use the model.
  - Trigger: webhook. A Python replay script reads the real delivery times of the orders in the risk file and calls the webhook once per delivery day, in date order, with the orders delivered that day (one execution per day, to fit the trial's execution limit).
  - The payload carries only `order_id` and `delivered_ts`. Lateness, review scores and the estimated date are never sent.
  - Flow B does not email one message per order. Each execution returns the list of surveys it would trigger, and the replay script writes them to a log.
  - If flow B does not fit the schedule, the README describes it as designed and marks it "not implemented".
- **Language model (Gemini API, free tier):**
  - A code node computes every number and builds a JSON with the week, the counts, the top states with their counts and the fixed model-quality sentence.
  - The model receives the JSON and writes the text with placeholders only (for example `{{n_flagged}}`, `{{top_state_1}}`). The prompt forbids digits, calculations, comparisons and causal wording.
  - A check node rejects the text if it contains any digit, any placeholder that is not in the JSON, or any word from a fixed list of number words, quantifiers and comparatives. A rejected text is replaced by a fixed template with the same placeholders, and the rejection is logged.
  - Only after the check does code replace the placeholders with the values. Every number in an email therefore comes from the code node. The model-quality sentence is fixed text from code, never generated.
  - Free-tier inputs and outputs may be used by the provider to improve its products. Only aggregated, public and anonymized Olist data is sent, and the README states this.
- **Secrets:** the Gemini key and the Gmail app password live only in the n8n credential store. The flow B webhook URL lives only in `.env`. `.env` and raw exports are ignored by Git from the first commit. The exported workflow JSON is checked for keys, passwords and URLs with tokens before each commit.
- **Limitations declared now:**
  - The risk file holds only orders that were later delivered (an upstream scope choice), so each week's population excludes orders never delivered.
  - Flow A runs after the purchase week closes, so some notices would reach orders already delivered. The count, and whether any of them was late, is reported by the check script.
  - The data is from 2018 and is replayed with a simulated clock.
  - n8n Cloud runs on a 14-day trial; the workflows are kept as exported JSON in this repository.
- **License:** the data files are derived from the Olist dataset and carry CC BY-NC-SA 4.0. They are downloaded at run time and not redistributed here.
