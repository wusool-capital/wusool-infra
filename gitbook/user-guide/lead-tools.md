# Website lead tools

Wusool Capital's website offers these tools to visitors. Each gives a result
or confirmation, and the visitor's contact and company details are recorded
for follow-up in Attio.

| Tool | What the visitor receives |
| --- | --- |
| **Valuation** | An estimated company valuation using several methods |
| **M&A Readiness** | A 0–100 readiness score and recommendations from 15 questions |
| **GCC SME Benchmark** | A comparison with relevant peer companies |
| **Buyer Network** | Registration as a buyer seeking acquisitions |
| **Get Started** | A confirmation that their enquiry to sell was received |
| **Referral form** | A confirmation that their referral partner details were received |
| **Gated reports** | The full report and a PDF download, after confirming their email |

To publish or change a report, see
[Publish reports and articles in Sanity](publish-in-sanity.md).

## Use a tool

1. Open the relevant tool page on the Wusool Capital website.
2. Enter accurate company and contact information and complete the required
   financial, questionnaire, or acquisition-preference fields.
3. Review the consent text and submit once.
4. Read the result on screen and follow any offered contact or booking action.

**Expected result:** Valuation shows a calculated report, Readiness returns a
score and advice, and Benchmark shows peer comparisons. Buyer Network and Get
Started confirm the submission.

## Example: complete a valuation

An owner of **Example Manufacturing** enters current revenue, cash, debt, and
contact details, accepts the consent statement, and submits the Valuation tool.

**Expected result:** after a short loading screen, the page shows a low,
midpoint, and high estimate marked **Preliminary**. It refines in place and
changes to **Done** once the full analysis finishes. The owner's company
appears in Attio shortly afterwards.

If the page reports a validation error, correct the highlighted field and
submit again. Amounts must be plain numbers, and years in business must be a
whole number.

## Read a gated report

Reports live at `wusoolcapital.com/reports`. Older `/insights` links to a
report redirect to its new page.

1. A new reader sees the free part (the first page by default), then a short
   form: name, email, and an optional organization. They also tick that they
   agree to the Privacy Policy.
2. The form emails a 6-digit code. The code expires after 10 minutes; use
   **Resend code** or **Use a different email** if needed.
3. Entering the code opens the full report and its **Download PDF** button.

**Expected result:** the reader appears in Attio as a person, plus an
organization when they gave one. Only readers who confirmed their email are
added. Returning readers skip the form.

## Find the submission in Attio

Search using the submitted email, company name, or domain. Valuation,
Readiness, Benchmark and Get Started information belongs with seller
context; Buyer Network information belongs with buyer context. Records can
appear a few moments after the on-screen result, so don't submit again while
waiting. Referral form submissions are not in Attio: the team gets an email
with the details, and the submission is stored in the Toolkit's database.

## Understand the result

- **Valuation** combines several standard valuation methods. AI and public
  search can add detail, but the valuation is still calculated without them.
- **Readiness** depends on AI judgment and has no substitute score. If the AI
  service is unavailable, the page asks the visitor to retry; their details
  are kept.
- **Benchmark** is calculated from a peer dataset without AI. Advisors can update
  the dataset from Claude.
- **Buyer Network** accepts the application straight away.

These are indicative decision-support outputs, not a formal valuation,
transaction recommendation, financing offer, or promise of contact.

## If a tool does not complete

Note the tool name, time, and exact error, then retry once. If it still
fails, or a result appeared but nothing reached Attio after a few minutes,
see [Troubleshooting and support](troubleshooting.md).
