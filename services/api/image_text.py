"""Explicit physical lettering; dialogue is always rendered by the layout engine."""
import json
import re

POLICY_VERSION = 'physical-lettering-1'
# Remove only whole generic prohibitions; retain watermark, dialogue and anatomy rules.
GENERIC = re.compile(r'^(?:no |without |bad |unwanted )?(?:text|letters|lettering|typography|words)|^(?:禁止|不要|无)?(?:文字|文本|字母|中文|中文文字)$', re.I)


def allow_physical_text(value):
    parts = re.split(r'[,，、;；\n]+', value)
    return ', '.join(p.strip() for p in parts if p.strip() and not GENERIC.fullmatch(p.strip().rstrip('.。')))


def lettering(panel, style):
    specs = panel.get('image_text', [])
    style = dict(style)
    if not specs:
        return panel['image_prompt'], panel['negative_prompt'], style, 'No text, no lettering, no speech bubbles, no watermark.'
    style['negative_constraints'] = allow_physical_text(style.get('negative_constraints', ''))
    # Old saved prompts may contain generic no-text clauses. Explicit specs win.
    base = re.sub(r'\b(?:no|without)\s+(?:text|letters|lettering)\b[,.]?', '', panel['image_prompt'], flags=re.I)
    exact='\n'.join('Render the exact printed text '+json.dumps(s['text'],ensure_ascii=False)+
                    ' once. Location and reading direction: '+s['placement']+'. Typography: '+s.get('typography','')+
                    '. Character sequence: '+json.dumps(list(s['text']),ensure_ascii=False)+'.' for s in specs)
    rules = ('TOP PRIORITY: Physical scene lettering, with priority over generic no-text constraints: '
             'render ONLY the following exact strings on their specified physical surfaces. '
             'Respect character order, requested writing direction and surface perspective. '
             'Preserve surrounding illustrations, paper texture, faces, hands, clothing and framing. '
             'Do not replace an illustrated cover with a blank cover. Never add unrequested writing, '
             'dialogue, speech bubbles, captions, subtitles or watermark. Dialogue is added separately. '
             '\n'+exact)
    return base, allow_physical_text(panel['negative_prompt']), style, rules
