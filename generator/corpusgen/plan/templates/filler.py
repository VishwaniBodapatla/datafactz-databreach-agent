"""filler.py — ordinary business text that surrounds the personal data.

Real documents are mostly NOT personal data: policy wording, case notes,
small talk, totals, dates, reference numbers. These banks make each document
read like a real one, so the PII sits inside normal text.

Rules for this file:
  * NO personal data here, ever. Filler is never recorded in the answer key.
  * Numbers are deliberately harmless shapes (amounts, short IDs, dates,
    extensions, codes) that a careless detector might still flag. They must
    never match an SSN (###-##-####), a 9- or 16-digit run, or a 555-01xx phone.
  * Each bank is large enough that long documents don't repeat themselves
    (DocBuilder passes a `used` set so a paragraph appears at most once per file).
"""

import random

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

PARAGRAPHS = {
    # ------------------------------------------------------------------ HR
    "hr": [
        "Your elected medical plan is the {plan} plan, effective {date}. The employee premium is "
        "${amount} per pay period, deducted pre-tax.",
        "Open enrollment runs for {days} days each fall. Changes outside that window require a "
        "qualifying life event such as marriage, birth, or loss of other coverage.",
        "The company matches 401(k) contributions up to {match_pct}% of eligible pay. Matching "
        "contributions vest over {years} years of service.",
        "Paid time off accrues at {hours} hours per pay period and carries over up to a maximum of "
        "{maxhours} hours at year end.",
        "Please complete the mandatory privacy and security training in the learning portal by {date}. "
        "The course takes about {minutes} minutes.",
        "Questions about this notice can be directed to the HR service desk at extension {ext}, "
        "Monday through Friday, 8:30 to 5:00.",
        "This letter replaces any earlier confirmation dated before {date}. Keep it with your other "
        "employment records.",
        "Dental coverage is provided through the {dental} plan. Preventive visits are covered at 100% "
        "and basic services at {oon_pct}% after the deductible.",
        "Vision benefits include one routine eye exam every 12 months and an allowance of ${copay}0 "
        "toward frames or contact lenses.",
        "Short-term disability coverage begins after a {days}-day elimination period and replaces "
        "{benefit_pct}% of base pay for up to 26 weeks.",
        "Basic life insurance equal to {multiple} times annual base salary is provided at no cost. "
        "Supplemental coverage can be purchased in $10,000 increments.",
        "If you waive medical coverage, you must provide proof of other coverage within {days} days "
        "of the start of the plan year.",
        "The Employee Assistance Program offers up to {sessions} confidential counseling sessions per "
        "issue per year at no cost to you or your household members.",
        "Your Flexible Spending Account election for the plan year is ${amount}. Unused funds above "
        "the carryover limit are forfeited after the grace period.",
        "Commuter benefits allow up to ${amount2} per month in pre-tax transit and parking expenses.",
        "Remember that changes to your direct deposit take one to two pay cycles to take effect. Do "
        "not close your old account until the new deposit has posted.",
        "Benefit statements for the prior year are available in the employee portal under My Pay > "
        "Documents.",
    ],
    # ------------------------------------------------------------------ claims
    "claims": [
        "The claim was received on {date} and assigned reference {ref}. Initial review is normally "
        "completed within {days} business days.",
        "The billed amount was ${amount}. After the plan's negotiated discount, the allowed amount "
        "is ${amount2}, of which the member responsibility is ${amount3}.",
        "Supporting documents received: itemized bill ({pages} pages), referral form, and the "
        "provider's visit summary.",
        "Per plan rules, out-of-network services are reimbursed at {oon_pct}% of the allowed amount "
        "once the annual deductible of ${deductible} has been met.",
        "A request for additional information was sent to the provider on {date}. The claim will be "
        "pended until a response is received or {days} days pass.",
        "Adjuster notes: coding reviewed, no duplicate submissions found in the last {months} months. "
        "Recommend approval pending eligibility check.",
        "Procedure code {cpt} was billed with modifier 25. The documentation supports a separately "
        "identifiable evaluation and management service on the same day.",
        "Coordination of benefits: no other coverage on file. If the member has secondary insurance, "
        "the claim should be resubmitted with the primary payer's remittance advice.",
        "The place of service on the claim is listed as office (11). Facility fees are not payable "
        "for this place of service under the current fee schedule.",
        "Prior authorization {ref} was on file for the dates of service and matches the units billed.",
        "Timely filing limit for this plan is {days} days from the date of service; this claim was "
        "received within the limit.",
        "Remark code {remark}: the billed amount is higher than the maximum allowable amount. The "
        "payment is based on the allowed amount.",
        "Payment will be issued to the provider in the next weekly payment cycle. The member will "
        "receive an Explanation of Benefits by mail.",
        "This claim was selected for routine quality review. No action is required from the member "
        "or provider at this time.",
        "The deductible accumulated to date for the plan year is ${amount3} of ${deductible}. The "
        "out-of-pocket maximum has not been met.",
    ],
    # ------------------------------------------------------------------ clinical
    "clinical": [
        "Patient arrived for the scheduled appointment at {time}. Vitals taken by nursing staff; "
        "blood pressure and temperature within normal range.",
        "Current medications reviewed and reconciled. No known drug allergies reported at this visit.",
        "Patient was advised to schedule a follow-up visit in {weeks} weeks and to call the clinic "
        "if symptoms worsen.",
        "Consent: I authorize the clinic to release information necessary for treatment, payment, "
        "and health care operations. This consent is valid for {months} months.",
        "Insurance card and photo ID were reviewed at check-in. Copay of ${copay} collected.",
        "Patient education provided on diet, activity, and medication adherence. Written materials "
        "given; patient verbalized understanding.",
        "Lab orders placed: comprehensive metabolic panel and lipid panel. Patient instructed to "
        "fast for {fast_hours} hours before the blood draw.",
        "Immunization record reviewed. Seasonal influenza vaccine offered and administered in the "
        "left deltoid without complication.",
        "Smoking status: never. Alcohol: occasional, socially. Exercise: walks {walks} times per week.",
        "Review of systems negative except as noted in the history of present illness.",
        "Care coordinator will contact the patient within {days} days to confirm the specialist "
        "referral and appointment time.",
        "Telehealth option discussed for the next visit; patient prefers an in-person appointment.",
        "Advance directive on file: no. Information about advance care planning was provided.",
    ],
    "soap_subjective": [
        "Patient reports symptoms began about {weeks} weeks ago and have been gradually improving "
        "with rest. Rates discomfort {pain}/10 today.",
        "States sleep has been fair, averaging {hours} hours per night. Denies fever, chills, or "
        "recent weight change.",
        "Reports good adherence to the current medication regimen with no missed doses in the "
        "past week.",
        "Patient notes increased stress at work recently and asks about options for managing it.",
        "Denies chest pain, shortness of breath, or palpitations. No recent travel.",
        "Has been checking readings at home and brought a log covering the last {days} days.",
    ],
    "soap_objective": [
        "Vitals: BP {bp}, HR {hr}, Temp 98.{tempd} F, RR 16, SpO2 98% on room air. Weight stable "
        "compared to the last visit.",
        "General: alert, oriented, no acute distress. HEENT: normocephalic, mucous membranes moist.",
        "Cardiovascular: regular rate and rhythm, no murmurs. Lungs: clear to auscultation "
        "bilaterally.",
        "Abdomen: soft, non-tender, normal bowel sounds. Extremities: no edema.",
        "Musculoskeletal: full range of motion in all extremities; mild tenderness noted on "
        "palpation without swelling.",
        "Most recent labs from {date} reviewed with the patient; values within expected ranges "
        "except as discussed.",
    ],
    "soap_plan": [
        "Continue current medication at the same dose. Recheck in {weeks} weeks.",
        "Order follow-up labs prior to the next visit. Results will be posted to the patient portal.",
        "Refer to physical therapy for {sessions} sessions focused on strengthening and mobility.",
        "Discussed lifestyle modifications including diet, regular activity, and sleep hygiene.",
        "Return precautions reviewed. Patient to call the clinic or go to urgent care if symptoms "
        "worsen.",
        "Prescription renewed for {days} days with {refills} refills sent to the preferred pharmacy.",
    ],
    # ------------------------------------------------------------------ support / CRM
    "support": [
        "I looked into this with our billing team this morning. The statement dated {date} shows a "
        "balance of ${amount}, which includes the adjustment we discussed.",
        "Your case number is {ref}. If you contact us again about this issue, please mention it so "
        "we can find the history quickly.",
        "Our records show the last payment of ${amount2} was received on {date} and applied the "
        "next business day.",
        "Sorry for the delay in getting back to you. We have had a higher volume of requests than "
        "usual this week.",
        "You can also manage autopay and paperless statements yourself in the member portal under "
        "Account Settings.",
        "I've added a note to your account so that any agent you speak with can see what we have "
        "already done.",
        "The duplicate charge has been reversed. Depending on your bank, the credit can take "
        "{days} business days to appear.",
        "I checked with the claims department and the claim has been reprocessed. You should receive "
        "an updated statement within two billing cycles.",
        "Please note that our offices will be closed on {date} for the holiday. Online services "
        "remain available.",
        "If you would like a copy of your statements for the past {months} months, you can request "
        "them in the portal or reply to this email.",
        "We've waived the late fee of ${copay}.00 as a one-time courtesy.",
        "Thank you for your patience while we sorted this out.",
    ],
    "chat_agent": [
        "Thanks for waiting. I'm pulling up your account now.",
        "I can help with that. Can you tell me a bit more about the charge you're seeing?",
        "I see a statement from {date} with a balance of ${amount}.",
        "That payment posted on {date}, so it should show as applied now.",
        "Let me check with the billing team. This may take a minute or two.",
        "I've submitted a request to correct that. You'll get a confirmation email shortly.",
        "Your reference number for this chat is {ref}.",
        "I understand the frustration. Let's get this fixed for you.",
        "The adjustment will show on your next statement.",
    ],
    "chat_customer": [
        "Hi, I have a question about my bill.",
        "There's a charge on my statement I don't recognize.",
        "I already paid this last month though.",
        "Ok, thanks. How long will that take?",
        "Can you also update my paperless setting?",
        "Sure, one second.",
        "I called last week but nobody got back to me.",
    ],
    # ------------------------------------------------------------------ IT
    "it": [
        "Work notes: user called the service desk at {time}. Account was locked after {count} "
        "failed sign-in attempts.",
        "Verified identity using the standard knowledge-based questions before making any change. "
        "Linked knowledge article KB{kb}.",
        "Multi-factor authentication re-registered on the user's phone. Session tokens revoked on "
        "all devices.",
        "Resolution time: {minutes} minutes. Category: Access / Password. Assignment group: "
        "Service Desk Tier {tier}.",
        "User was reminded of the password policy: minimum 14 characters, no reuse of the last "
        "{count2} passwords.",
        "Escalated to Identity and Access Management because the account was flagged by the "
        "risk engine. IAM cleared the flag after review.",
        "Customer satisfaction survey sent on closure. Ticket auto-closes in {days} days if no reply.",
        "Related incident INC{inc} was resolved by the same change.",
    ],
    # ------------------------------------------------------------------ finance / contracts
    "finance": [
        "Payment terms are net {days} days from the invoice date. A late fee of {late_pct}% per "
        "month applies to overdue balances.",
        "Remit payment by ACH using the remittance details on file. Reference the invoice number "
        "{ref} with your payment.",
        "Freight and handling charges of ${amount} are included in the total above.",
        "Prices are as agreed in the master services agreement and are fixed through the end of "
        "the current term.",
        "Please notify us of any billing discrepancies within {days} days of receipt.",
    ],
    "contract": [
        "This Agreement begins on the Effective Date and continues for an initial term of {years} "
        "years, renewing automatically for successive one-year terms unless either party gives "
        "{days} days' written notice of non-renewal.",
        "Supplier shall perform the Services in a professional and workmanlike manner consistent "
        "with generally accepted industry standards.",
        "Customer shall pay all undisputed invoices within {days} days of receipt. Disputed amounts "
        "shall be resolved in good faith within thirty days.",
        "Each party shall protect the other party's Confidential Information using at least the "
        "same degree of care it uses to protect its own confidential information, and no less than "
        "reasonable care.",
        "Supplier shall maintain administrative, physical and technical safeguards appropriate to "
        "the nature of the data processed, and shall notify Customer of any security incident "
        "without undue delay and in any event within {hours2} hours.",
        "Neither party's aggregate liability under this Agreement shall exceed the fees paid in "
        "the {months} months preceding the event giving rise to the claim.",
        "Supplier shall maintain commercial general liability insurance of not less than "
        "${coverage} per occurrence and provide certificates of insurance on request.",
        "Either party may terminate this Agreement for material breach that remains uncured "
        "thirty days after written notice.",
        "Upon termination, Supplier shall return or securely destroy all Customer data within "
        "{days} days and certify the destruction in writing.",
        "This Agreement is governed by the laws of the State of Delaware, without regard to its "
        "conflict-of-law principles.",
        "Supplier may not subcontract any part of the Services without Customer's prior written "
        "consent, which shall not be unreasonably withheld.",
        "Service levels: Supplier shall meet the availability target of 99.{sla}% measured "
        "monthly. Service credits are Customer's sole remedy for missed service levels.",
        "Any notice under this Agreement shall be in writing and delivered by courier or email to "
        "the addresses set out in the signature block.",
        "This Agreement, together with its schedules, constitutes the entire agreement between the "
        "parties and supersedes all prior proposals and understandings.",
    ],
    # ------------------------------------------------------------------ policy
    "policy": [
        "This policy applies to all workforce members, including employees, contractors, "
        "temporary staff and volunteers who access company systems or information.",
        "Information is classified as Public, Internal, Confidential or Restricted. Protected "
        "health information and payment card data are always classified as Restricted.",
        "Restricted information may only be stored in approved systems. It must never be saved to "
        "personal email accounts, removable media or unapproved cloud storage.",
        "Access to systems is granted based on job role and the principle of least privilege. "
        "Managers must review their team's access every {months} months.",
        "Accounts are disabled within {hours2} hours of a workforce member's separation. Shared "
        "accounts are prohibited except where approved by the Security Office.",
        "Passwords must be at least 14 characters. Multi-factor authentication is required for "
        "remote access, email and all systems containing Restricted information.",
        "Laptops and mobile devices must use full-disk encryption and automatically lock after "
        "{minutes} minutes of inactivity.",
        "Printed documents containing Restricted information must be collected from printers "
        "immediately and disposed of in locked shred bins.",
        "Suspected security incidents must be reported to the service desk immediately. Do not "
        "attempt to investigate or contain an incident on your own.",
        "The Incident Response Team will assess each report, contain the incident, and coordinate "
        "with Legal and Compliance on any notification obligations.",
        "Records are retained according to the records retention schedule. When the retention "
        "period ends, records are destroyed securely unless subject to a legal hold.",
        "Vendors with access to Restricted information must sign a business associate agreement "
        "and complete the vendor security assessment before access is granted.",
        "All workforce members must complete security awareness training at hire and annually "
        "thereafter. Completion is tracked by the learning management system.",
        "Phishing simulations are conducted {count3} times per year. Repeat failures result in "
        "additional training.",
        "Violations of this policy may result in disciplinary action, up to and including "
        "termination of employment or contract.",
        "Exceptions to this policy must be requested in writing, approved by the Chief "
        "Information Security Officer, and reviewed at least annually.",
        "Backups of critical systems are performed daily and tested quarterly. Backup media is "
        "encrypted and stored offsite.",
        "Remote work is permitted from secure locations only. Public Wi-Fi may be used only with "
        "the company VPN connected.",
        "Audit logs for systems containing Restricted information are retained for at least "
        "{years} years and reviewed for suspicious activity.",
        "This policy is reviewed annually by the Security Office and approved by the Compliance "
        "Committee.",
    ],
    # ------------------------------------------------------------------ meetings / general
    "minutes": [
        "Call to order at {time}. Quorum confirmed. Minutes of the previous meeting approved "
        "without changes.",
        "Operations update: claims backlog reduced to {count} open items, the lowest level this "
        "year. Average turnaround is now {days} days.",
        "Finance update: operating expenses are {pct_small}% under budget year to date, mainly due to "
        "delayed hiring in two departments.",
        "IT update: the document management migration is {migr}% complete. Remaining shares will "
        "move over the next two weekends.",
        "Compliance update: annual privacy training completion is at {csat_pct}%. Managers will "
        "follow up with staff who have not completed it.",
        "Facilities update: the new clinic location will open on {date} pending final inspection.",
        "Action: HR to circulate the revised remote work guidelines by the end of the month.",
        "Action: Patient Accounts to report on the statement redesign pilot at the next meeting.",
        "Discussion of call-center staffing for open enrollment; agreed to hire {count2} seasonal "
        "agents.",
        "The committee reviewed the vendor scorecard. Two vendors are on watch for missed service "
        "levels.",
        "Next meeting scheduled for {date}. Meeting adjourned at {time}.",
        "Customer experience update: average speed to answer improved to {minutes} seconds.",
    ],
    "general": [
        "The quarterly town hall is scheduled for {date} in the main conference room, with a "
        "video link for remote staff.",
        "Facilities reminds everyone that the third-floor printer will be replaced on {date}.",
        "The IT team completed the migration of {count} shared folders to the new document "
        "management system ahead of schedule.",
        "Customer satisfaction scores for the quarter rose to {csat_pct}%, up from the previous "
        "quarter's results.",
        "Please submit expense reports by the {day}th of the month to be included in the next "
        "reimbursement cycle.",
        "The leadership team approved a budget of ${amount} for the new clinic waiting-room "
        "upgrades.",
        "Congratulations to the {team} team on {years} years without a lost-time safety incident.",
        "The parking garage will be closed for resurfacing on {date}. Please use the overflow lot.",
        "The annual charity drive raised ${amount2} for the regional food bank. Thank you to everyone "
        "who donated.",
        "Reminder: badges must be worn visibly at all times in clinical areas.",
        "The wellness program's step challenge starts {date}. Teams of up to {sessions} can register "
        "in the portal.",
        "The cafeteria will offer extended hours during open enrollment.",
        "Welcome to the {count2} new colleagues who joined us this month across five departments.",
    ],
    # ------------------------------------------------------------------ notices printed on EOBs / letters
    "rights_notice": [
        "Your right to appeal: if you disagree with how this claim was processed, you may file an "
        "appeal within 180 days of the date of this notice. Your appeal must be in writing and "
        "should include a copy of this statement and any information that supports your request.",
        "Expedited appeals: if waiting the standard time could seriously jeopardize your life, "
        "health or ability to regain maximum function, you may request an expedited review. "
        "Decisions on expedited appeals are made within 72 hours.",
        "External review: after you have exhausted the plan's internal appeal process, you may "
        "have the right to request an external review by an independent review organization at "
        "no cost to you.",
        "You have the right to request, free of charge, copies of all documents, records and "
        "other information relevant to your claim, including the diagnosis and treatment codes "
        "and their meanings.",
        "Nondiscrimination notice: Northwind Meridian Health Services complies with applicable "
        "federal civil rights laws and does not discriminate on the basis of race, color, national "
        "origin, age, disability or sex.",
        "Language assistance: free language services are available to you. Interpreters and "
        "translated documents can be requested by calling Member Services. Hearing-impaired "
        "members may use the relay service.",
        "Fraud prevention: if you see charges for services you did not receive, call our "
        "confidential fraud hotline. You do not have to give your name.",
        "Keep this statement for your records. You may need it to file a claim with a secondary "
        "insurance plan or for tax purposes.",
        "Your plan year runs from January 1 through December 31. Deductible and out-of-pocket "
        "amounts reset at the start of each plan year.",
        "This notice was produced automatically. If any information about your coverage appears "
        "incorrect, contact Member Services before the end of the plan year.",
    ],
    # ------------------------------------------------------------------ policy procedures
    "policy_procedures": [
        "Requests for new access are submitted through the service portal and approved by the "
        "requester's manager and the system owner.",
        "Privileged accounts are separate from day-to-day accounts and are used only for "
        "administrative tasks.",
        "Access reviews are documented, and any access that is no longer required is removed "
        "within five business days.",
        "Guest wireless networks are isolated from the corporate network and from clinical systems.",
        "Workstations are patched within 30 days of a security update being released; critical "
        "updates are applied within 7 days.",
        "Removable media is blocked by default. Exceptions require Security Office approval and "
        "an encrypted, company-issued device.",
        "Email containing Restricted information sent outside the company must use the secure "
        "messaging option.",
        "Visitors must sign in, wear a visitor badge and be escorted in areas where Restricted "
        "information is processed.",
        "Clean desk: Restricted documents must be locked away when the desk is unattended.",
        "Screens displaying patient information must not be visible from public areas.",
        "Incident reports must include what happened, when it was discovered, which systems or "
        "records may be affected, and any actions already taken.",
        "The Incident Response Team maintains a log of all incidents, including those determined "
        "not to involve Restricted information.",
        "Evidence related to a security incident must be preserved and must not be altered or "
        "deleted while an investigation is open.",
        "Legal holds suspend normal destruction schedules for the records they cover until the "
        "hold is formally released.",
        "Vendors are re-assessed every two years, or sooner if their service changes significantly.",
        "Training records are retained for six years and are available for audit on request.",
        "New applications that will store Restricted information require a security review "
        "before they are placed into production.",
        "Encryption keys are managed by the infrastructure team and rotated according to the "
        "key management standard.",
        "Third-party remote access is time-limited and monitored for the duration of the session.",
        "Security exceptions are tracked in a register that lists the risk, the compensating "
        "controls and the expiry date.",
    ],
    # ------------------------------------------------------------------ meeting discussion
    "minutes_discussion": [
        "Members discussed the root cause and agreed that the process change should be piloted "
        "before it is rolled out to all teams.",
        "The chair asked for a breakdown by region at the next meeting so trends can be compared.",
        "Concerns were raised about staffing during the holiday period; managers will review "
        "coverage plans.",
        "The committee agreed that no budget change is needed this quarter.",
        "A brief demonstration of the new reporting dashboard was given; feedback will be "
        "collected through the end of the month.",
        "It was noted that the vendor has already acknowledged the issue and committed to a fix.",
        "The item will remain open on the action log until the next status update.",
        "There was general agreement that communication to front-line staff should be simplified.",
        "Members requested that the updated procedure be added to the onboarding materials.",
        "No objections were raised and the recommendation was approved.",
        "The group asked IT to confirm whether the change affects the member portal.",
        "Follow-up meeting with the vendor to be scheduled by Procurement.",
    ],
    # ------------------------------------------------------------------ patient instructions
    "clinical_instructions": [
        "Take medications exactly as prescribed. Do not stop or change a medication without "
        "talking to your care team first.",
        "Keep a written list of your current medications and bring it to every appointment.",
        "Call the clinic if you develop a fever over 101 F, increasing pain, or any new symptom "
        "that worries you.",
        "For emergencies, call 911 or go to the nearest emergency department.",
        "Test results are usually available in the patient portal within three to five business "
        "days. Your care team will contact you about anything that needs follow-up.",
        "Please arrive 15 minutes early for your next appointment and bring your insurance card.",
        "If you need to cancel, please call at least 24 hours in advance so the time can be "
        "offered to another patient.",
        "Ask about our nurse advice line, which is available 24 hours a day for non-emergency "
        "questions.",
        "You can request a copy of your visit summary at the front desk or download it from the "
        "patient portal.",
        "Notice of privacy practices: we may use and share your health information for "
        "treatment, payment and health care operations. You have the right to request "
        "restrictions and to receive an accounting of certain disclosures.",
    ],
    "contract_defs": [
        "\"Affiliate\" means any entity that controls, is controlled by, or is under common "
        "control with a party.",
        "\"Confidential Information\" means all non-public information disclosed by one party to "
        "the other, whether orally or in writing, that is designated as confidential or that "
        "reasonably should be understood to be confidential.",
        "\"Customer Data\" means all data provided by or on behalf of Customer, including any "
        "protected health information.",
        "\"Deliverables\" means the materials Supplier provides to Customer as described in a "
        "Statement of Work.",
        "\"Services\" means the services described in each Statement of Work executed under this "
        "Agreement.",
        "\"Statement of Work\" means a document signed by both parties describing the Services, "
        "fees and schedule for a specific engagement.",
        "\"Security Incident\" means any actual or reasonably suspected unauthorized access to, "
        "or acquisition, use or disclosure of, Customer Data.",
        "\"Business Day\" means any day other than a Saturday, Sunday or U.S. federal holiday.",
    ],
}


def _values(rng: random.Random) -> dict:
    """Harmless numbers for the placeholders (never PII-shaped)."""
    def money(lo, hi):
        return f"{rng.randint(lo, hi):,}.{rng.randint(0, 99):02d}"
    return {
        "plan": rng.choice(["Bronze PPO", "Silver HMO", "Gold PPO", "High Deductible HSA"]),
        "dental": rng.choice(["Dental Basic", "Dental Plus", "Dental PPO"]),
        "date": f"{rng.choice(MONTHS)} {rng.randint(1, 28)}, 2023",
        "amount": money(20, 4800), "amount2": money(20, 3000), "amount3": money(5, 600),
        "deductible": f"{rng.choice([500, 1000, 1500, 2500, 3000]):,}",
        "coverage": f"{rng.choice([1, 2, 5])},000,000",
        "days": rng.choice([5, 10, 14, 30, 45, 60, 90]), "weeks": rng.randint(2, 8),
        "months": rng.choice([6, 12, 18, 24]), "years": rng.randint(2, 7),
        "match_pct": rng.choice([3, 4, 5, 6]), "oon_pct": rng.choice([60, 70, 80]),
        "late_pct": rng.choice(["1", "1.5", "2"]), "csat_pct": rng.randint(82, 97),
        "benefit_pct": rng.choice([60, 66, 70]), "pct_small": rng.randint(2, 9),
        "migr": rng.randint(55, 95), "multiple": rng.choice([1, 2]),
        "hours": rng.choice([4, 5, 6, 8]), "maxhours": rng.choice([80, 120, 160]),
        "hours2": rng.choice([24, 48, 72]), "minutes": rng.randint(5, 90),
        "ext": rng.randint(2000, 7999), "ref": f"REF-{rng.randint(10000, 99999)}",
        "pages": rng.randint(2, 9),
        "time": f"{rng.randint(8, 16)}:{rng.choice(['00', '15', '30', '45'])}",
        "copay": rng.choice([15, 20, 25, 30, 40]), "count": rng.randint(3, 1400),
        "count2": rng.randint(5, 40), "count3": rng.randint(2, 6),
        "kb": rng.randint(1000, 9999), "inc": rng.randint(1000000, 9999999),
        "tier": rng.randint(1, 2), "day": rng.randint(10, 25),
        "sessions": rng.randint(4, 12), "refills": rng.randint(0, 3),
        "cpt": rng.choice(["99213", "99214", "80053", "85025", "93000", "71046"]),
        "remark": rng.choice(["PDC", "N130", "CO-45", "PR-2"]),
        "bp": f"{rng.randint(108, 142)}/{rng.randint(68, 92)}", "hr": rng.randint(58, 96),
        "tempd": rng.randint(0, 9), "pain": rng.randint(1, 7), "fast_hours": rng.choice([8, 10, 12]),
        "walks": rng.randint(1, 6), "sla": rng.choice(["5", "9", "95"]),
        "team": rng.choice(["Facilities", "Claims Intake", "Pharmacy", "Logistics"]),
    }


def filler(rng: random.Random, topic: str, n: int, used: set[str] | None = None) -> list[str]:
    """n paragraphs on a topic, with harmless numbers filled in.
    `used` remembers paragraphs already in this document, so none appears twice."""
    used = used if used is not None else set()
    bank = [p for p in PARAGRAPHS[topic] if p not in used]
    chosen = rng.sample(bank, min(n, len(bank)))
    used.update(chosen)
    return [p.format(**_values(rng)) for p in chosen]
