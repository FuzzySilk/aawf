"""Typed saved-source tools. No retrieval, permission or accounting shortcuts."""
import re

from .review_protocol import obj

SOURCE_ID = {'type':'string','minLength':1,'maxLength':100,
             'pattern':'^source_[a-zA-Z0-9_]+$',
             'description':'Saved source ID returned by web_fetch or web_sources, never a URL. Fetch a URL with web_fetch first.'}

SCHEMAS = {
    'web_read': obj({'source_id':dict(SOURCE_ID),
                     'start_line':{'type':'integer','minimum':1},
                     'max_lines':{'type':'integer','minimum':1,'maximum':60}}),
    'web_find': obj({'source_id':dict(SOURCE_ID),
                     'query':{'type':'string','minLength':1,'maxLength':200}}),
}
NAMES = {'aawf_' + name for name in SCHEMAS}


def functions(advertised):
    return [{'type':'function','name':'aawf_'+name,'strict':True,'parameters':schema,
             'description':('Read numbered lines from a saved source, without network access. '
                            'Use start_line and a COUNT of 1–60 lines, not an ending line number. '
                            'Only returned lines count as inspection; follow next_line when truncated.'
                            if name=='web_read' else
                            'Find literal text in a saved source without network access. Matches help locate passages; '
                            'use web_read for context and independent citation inspection.')}
            for name,schema in SCHEMAS.items() if name in advertised]


def arguments(name, value):
    schema = SCHEMAS[name]
    if not isinstance(value,dict) or set(value)!=set(schema['properties']):
        raise ValueError('research_tool_fields')
    for key,spec in schema['properties'].items():
        item = value[key]
        if spec['type']=='integer':
            if type(item) is not int or item<spec['minimum'] or ('maximum' in spec and item>spec['maximum']):
                raise ValueError('research_tool_range')
        elif not isinstance(item,str) or not item.strip() or len(item)>spec['maxLength']:
            raise ValueError('research_tool_text')
        elif 'pattern' in spec and not re.fullmatch(spec['pattern'],item):
            raise ValueError('research_tool_source_id')
    return {'name':name,'arguments':value}
