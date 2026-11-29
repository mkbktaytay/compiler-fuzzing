import re
from .common import digest

def normalize(text):
    text = re.sub(r'0x[0-9a-fA-F]+', '<addr>', text)
    text = re.sub(r'(?:/[^\s:]+)+', '<path>', text)
    return re.sub(r':\d+(?::\d+)?', ':<line>', text)

def group_signature(failure, evaluation):
    import json
    diagnostics = []
    for key in failure['configurations']:
        item = evaluation.get('matrix', {}).get(key)
        if item and item.get('compile'):
            diagnostics.append(normalize(item['compile']['stderr']))
    # Output hashes keep silent mismatches distinct. Groups are heuristic, never bug counts.
    return digest(json.dumps({'type': failure['type'], 'stage': failure['stage'],
        'configurations': failure['configurations'], 'observation': failure['observation'],
        'diagnostics': diagnostics}, sort_keys=True))
