# Curated, explainable prototype mapping. Not ML or a prediction of future jobs.
INTERESTS = {
  'Semiconductors': {'branches':['ECE','VLSI','EEE'],'note':'Electronics and chip-related study paths; check each college curriculum.'},
  'Artificial Intelligence': {'branches':['CSE','AIML','ISE','ECE'],'note':'Software, mathematical and embedded-AI pathways.'},
  'Robotics': {'branches':['ECE','MECH','EEE','CSE'],'note':'Control systems, mechanical design and embedded computing.'},
  'Cybersecurity': {'branches':['CSE','ISE','AIML'],'note':'Computer networks, systems and security foundations.'},
  'Software Development': {'branches':['CSE','ISE','AIML'],'note':'Software engineering and computer science foundations.'},
  'Electric Vehicles': {'branches':['EEE','MECH','ECE'],'note':'Power electronics, mechanical and control systems.'},
  'Sustainability': {'branches':['CIVIL','MECH','EEE'],'note':'Energy, environment and infrastructure pathways.'}
}

def branch_relevance(branch_code: str, interests:list[str]):
    if not interests:
        return 'No specific interest selected',0
    hits=[(name,INTERESTS[name]) for name in interests if name in INTERESTS and branch_code.upper() in INTERESTS[name]['branches']]
    if hits:
        name,ref=hits[0]
        return f'Matches your interest in {name}. {ref["note"]}',min(3,len(hits))*25
    return 'Consider comparing the curriculum against your stated interests.',0
