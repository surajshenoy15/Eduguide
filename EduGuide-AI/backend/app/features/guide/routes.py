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
    {'question': 'How accurate are the predictions?', 'answer': 'We test the model by predicting past rounds we already know. When the previous round of the same year is known, the expected closing rank is usually within about 15%. Before counselling starts it is less certain, so every college shows a likely range, not just one number. Cutoffs can still jump, as KCET Round 3 did in 2026.'},
    {'question': 'Is a college or seat guaranteed?', 'answer': 'No. Predictions are estimates from past closing ranks. Only KEA or COMEDK allot seats, and seat numbers, applicants and rules change every year. Always check the official websites before you enter options or pay any fee.'},
    {'question': 'What do Safer, Target and Reach mean?', 'answer': 'Safer: the college usually closes well after your rank. Target: it closes close to your rank. Reach: it usually closes before your rank, so it is possible but less likely. Keep a mix of all three in your list.'},
    {'question': 'What is a closing rank?', 'answer': 'The rank of the last student who got a seat in a college, branch, category and round. If your rank is better (a smaller number) than the closing rank, you had a chance in that round.'},
    {'question': 'Which category should I choose?', 'answer': 'Choose the category printed on your KEA or COMEDK documents, for example GM, 2AG or SCG. If you are not sure, check your verification slip or the official counselling notice.'},
    {'question': 'Which round should I pick?', 'answer': 'Pick the round you are preparing for. Later rounds usually close at higher (worse) ranks than Round 1, so a college that looks like a Reach in Round 1 can become a Target later.'},
    {'question': 'Can I check two branches together?', 'answer': 'Yes. Choose up to two branches, for example CSE and AI and ML. You get both in one report and can sort or filter by branch.'},
    {'question': 'What do I get when I pay?', 'answer': 'A full report for the details you entered: every college grouped into Safer, Target and Reach, expected closing ranks with ranges, comparisons, your own ordered list, and a PDF that is also emailed to you. You can reopen it any time from My reports.'},
    {'question': 'Can I get a refund?', 'answer': 'If you were charged twice or the report did not open, write to us within 7 days and we refund the full amount to your original payment method. See the Terms of Service for details.'},
    {'question': 'Is Namma College part of KEA or COMEDK?', 'answer': 'No. Namma College is independent and not connected with KEA, COMEDK or any college.'},
]

@router.get('')
def guide():
    return {'steps': STEPS, 'notice': 'Guidance only; official counselling information always takes precedence.'}

@router.get('/faqs')
def faqs():
    return {'faqs': FAQS}
