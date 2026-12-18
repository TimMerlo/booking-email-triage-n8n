# Booking Email Triage: n8n + Claude + Supabase

Turns an unstructured freight booking request into structured data, calculates the chargeable weight, checks what is missing, and prepares a **draft reply for a human to review**. Nothing is sent to the customer automatically. All data in this repository is fake.

## Demo video (1:58)

https://github.com/user-attachments/assets/9e48a579-a535-4706-be12-ec883776ddcb

A booking email comes in, Claude extracts the shipment details,
n8n calculates the chargeable weight and drafts a reply.
Automation developed by Teymur Adigozalov. Fake data, AI voice.

## The problem

Forwarders and cargo agents receive many booking and quote requests by email. Each one has to be retyped before anyone can quote: route, pieces, weight, dimensions, goods, dangerous goods, ready date. Details are often missing, units are mixed (kg and lb, cm and inches), and each missing detail costs a back-and-forth email.

## The solution

A form (standing in for the bookings inbox in this demo) takes the email. The workflow:

1. **Claude reads the email** and returns a fixed JSON structure. It must write `null` for anything not stated and is told never to guess.
2. **Code does the maths, not the model.** Units are converted (lb to kg, inches to cm), volumetric weight is calculated with the IATA 6000 cm3 per kg rule, and the chargeable weight is the higher of gross and volumetric, rounded up to 0.5 kg.
3. **Code checks completeness.** Eight required fields: origin, destination, pieces, weight, dimensions, goods, dangerous goods yes/no, ready date.
4. **Claude drafts the reply.** If something is missing, the draft asks only for the missing items. If all is complete, it confirms the details and says a quote will follow (no prices). Dangerous goods get a flag and a request for the DG documents.
5. **Saves** the request to Supabase and **sends** the summary and the draft to the booking desk on Telegram for review.

## The workflow

![n8n workflow](docs/n8n_workflow_canvas.png)

## Design choices

- **Human in the loop.** The draft is never sent automatically. A person checks every reply.
- **LLM for language, code for numbers.** Weights and calculations are never left to the model.
- **Never silent.** If the LLM fails, the status is `extraction_failed` or the draft comes from a template, and the message still goes out.
- **Retries** on every network step.

## Try it with fake data

Four sample emails are in `sample/emails/`: a complete request, one in pounds and inches with missing information, dangerous goods (lithium batteries), and a vague one.

1. Run `sql/01_booking_requests.sql` in the Supabase SQL Editor.
2. Import `n8n/Booking_Email_Triage_workflow.json` into n8n and connect credentials: Supabase API, Anthropic API, Telegram API.
3. Fill in the project URL and Telegram chat ID in the node **Config (edit me)**.
4. Open the form (`/form/booking`), paste an email and submit.

Example: the vague email. The report lists what is missing and the draft reply asks only for those items. It is never sent automatically.

![Telegram message](docs/telegram_booking.png)

## Results

Measured from real runs of this workflow on the four fake sample emails (plus one deliberately wrong input):

| Sample email | Status | Chargeable weight | Notes |
|---|---|---|---|
| Complete, metric (3 crates) | complete | 480 kg | volumetric 480 kg is higher than gross 240 kg, flagged |
| Pounds and inches, missing info | missing_info | 227 kg | 500 lb converted to 226.8 kg; asks only for DG and ready date |
| Lithium batteries | complete + DG flag | 35 kg | draft asks for the DG declaration, UN number and safety data sheet |
| Vague ("ship some stuff to Houston next week") | missing_info | not calculated | "next week" was **not** turned into a date |

- **Accuracy:** on these four emails, every extracted value matched the email, and I checked all calculations by hand.
- **Run time:** about 7 to 12 seconds from submit to Telegram message, including two Claude calls.
- **Cost:** about USD 0.0004 per request (about 800 input and 900 output tokens in total, Claude Haiku 5.5).
- **Failure behaviour:** when I pasted a file name instead of the email text, Claude found only the route from the subject and returned `null` for the rest. The workflow reported the missing fields instead of guessing.

This is a small demo test, not a benchmark. A fair next step is a set of 30 or more real-style emails with a scored accuracy check.

## What I would add next

- Read the real inbox (Gmail or Outlook trigger) instead of a form.
- A rate lookup so the draft can include a price after approval.
- A test set of 30 real-style emails and an accuracy score for the extraction.

---

Developed by **Teymur Adigozalov** · [GitHub profile](https://github.com/TimMerlo)
