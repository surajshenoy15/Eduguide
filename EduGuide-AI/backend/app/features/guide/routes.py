"""Public guide data with explicit educational, non-guarantee descriptions."""
from fastapi import APIRouter

router = APIRouter(prefix='/guide', tags=['How to Use'])
STEPS = [
    {'number': 1, 'title': 'Choose your exam and round', 'description': 'Pick KCET or COMEDK, and the counselling round you want to plan for.'},
    {'number': 2, 'title': 'Enter your rank, category and branch', 'description': 'Copy your rank and category code from your rank card. If you want to stay near certain cities, add them too.'},
    {'number': 3, 'title': 'Open your report', 'description': 'Sign in with a code sent to your email and pay once. Your report opens straight away and stays in My reports.'},
    {'number': 4, 'title': 'Build your list', 'description': 'Add the colleges you like and put the one you want most at the top. Save the list as a PDF for option entry.'},
    {'number': 5, 'title': 'Compare and ask', 'description': 'Select two or three colleges to see them side by side, then ask the assistant which suits you better.'},
]
FAQS = [
    {'question': 'What is a closing rank?', 'answer': 'It is the historical rank at which the last seat in a particular exam, round, category, quota and programme was allotted. Past cutoffs do not guarantee future admission.'},
    {'question': 'Which reservation category should I use?', 'answer': 'Use the category applicable to your official eligibility and counselling process. Check KEA or COMEDK documentation if unsure.'},
    {'question': 'What do reach, target and safer mean?', 'answer': 'Safer means the cutoff is comfortably beyond your rank, Target means it is close to your rank, and Reach means it closed slightly before your rank. They help you plan. They are not a promise of a seat.'},
    {'question': 'What happens after payment?', 'answer': 'Once the server verifies payment, your report is available under My reports and you can reopen it without another payment.'},
    {'question': 'Is EduGuide an official counselling authority?', 'answer': 'No. EduGuide is independent. Only the official counselling authority decides actual allotment.'},
]

@router.get('')
def guide():
    return {'steps': STEPS, 'notice': 'Guidance only; official counselling information always takes precedence.'}

@router.get('/faqs')
def faqs():
    return {'faqs': FAQS}
