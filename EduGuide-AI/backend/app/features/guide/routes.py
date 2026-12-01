"""Public guide data with explicit educational, non-guarantee descriptions."""
from fastapi import APIRouter

router = APIRouter(prefix='/guide', tags=['How to Use'])
STEPS = [
    {'number': 1, 'title': 'Choose KCET or COMEDK', 'description': 'Select the exam you appeared for so results use the appropriate counselling records.'},
    {'number': 2, 'title': 'Enter rank and category', 'description': 'Provide your actual entrance rank and counselling category. Check these details against official documents.'},
    {'number': 3, 'title': 'Select preferences', 'description': 'Select your preferred engineering branch and counselling round.'},
    {'number': 4, 'title': 'Review and acknowledge', 'description': 'Check your summary, read the Terms and Privacy Notice, and acknowledge that admission cannot be guaranteed.'},
    {'number': 5, 'title': 'Verify email with OTP', 'description': 'After completing your details, verify your email using a one-time password. Your draft is not lost.'},
    {'number': 6, 'title': 'Complete the secure payment', 'description': 'Pay only through the approved Cashfree checkout. EduGuide confirms successful payment on its server.'},
    {'number': 7, 'title': 'Read your report', 'description': 'Check the year, counselling round, category and official source for every available historical cutoff.'},
    {'number': 8, 'title': 'Save, compare and download', 'description': 'Reopen purchased reports without repaying. Save and compare programmes where the feature is available.'},
    {'number': 9, 'title': 'Ask the AI assistant', 'description': 'When available, ask questions about your report. AI explanations are advisory and can be uncertain.'},
]
FAQS = [
    {'question': 'What is a closing rank?', 'answer': 'It is the historical rank at which the last seat in a particular exam, round, category, quota and programme was allotted. Past cutoffs do not guarantee future admission.'},
    {'question': 'Which reservation category should I use?', 'answer': 'Use the category applicable to your official eligibility and counselling process. Check KEA or COMEDK documentation if unsure.'},
    {'question': 'What do reach, target and safer mean?', 'answer': 'Safer means historically within a matching cutoff, Target means near that historical cutoff, and Reach means historically above it. They are planning heuristics, not probabilities or confirmed seat offers.'},
    {'question': 'What happens after payment?', 'answer': 'Once the server verifies payment, your report is available under My Predictions and you can reopen it without another payment.'},
    {'question': 'Is EduGuide an official counselling authority?', 'answer': 'No. EduGuide is independent. Only the official counselling authority decides actual allotment.'},
]

@router.get('')
def guide():
    return {'steps': STEPS, 'notice': 'Guidance only; official counselling information always takes precedence.'}

@router.get('/faqs')
def faqs():
    return {'faqs': FAQS}
