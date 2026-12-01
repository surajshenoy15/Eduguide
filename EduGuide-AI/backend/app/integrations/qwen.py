"""Optional self-hosted commercial-friendly research extractor.

Model license must be independently confirmed for the exact checkpoint.
The extraction output is ALWAYS a review draft, not a verified career trend.
"""
import json
import httpx
from app.core.config import get_settings

settings=get_settings()

def draft_from_research_metadata(title:str,source_url:str):
    if not settings.ollama_url:
        return None
    prompt=(
       'Act as a research metadata classifier. Only use the supplied title and URL. '
       'Do not assert hiring growth, investment amounts, job counts or causal claims. '
       'Return JSON with keys summary (max 250 chars), possible_branches (array of branch codes drawn from ECE CSE EEE AIML ISE MECH CIVIL), '
       'needs_full_text (true). State evidence is limited to a paper title.\n'
       f'Title: {title[:700]}\nURL: {source_url[:600]}'
    )
    try:
        with httpx.Client(timeout=80) as client:
            r=client.post(settings.ollama_url.rstrip('/')+'/api/generate',json={'model':settings.qwen_model,'prompt':prompt,'stream':False,'format':'json','options':{'temperature':0.0,'num_predict':300}})
            r.raise_for_status()
            data=json.loads(r.json().get('response','{}'))
            if not isinstance(data,dict):return None
            valid={'ECE','CSE','EEE','AIML','ISE','MECH','CIVIL'}
            return {'summary':str(data.get('summary',''))[:250], 'branches':[str(b).upper() for b in data.get('possible_branches',[]) if str(b).upper() in valid]}
    except (ValueError,KeyError,TypeError,httpx.HTTPError):
        return None
