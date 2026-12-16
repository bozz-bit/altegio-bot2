p='report_watch.py';lines=open(p,encoding='utf-8').read().split('\n')
i=next(k for k,l in enumerate(lines) if l.strip().startswith('markers = ['))
assert 'без' in lines[i+1]
new=[
"    # Owner 2026-12-09: «След запись/прием», «Аб 1/7», «Всё оплачено», «Остаток» are visit reports too.",
r"    markers = [r'след(?:ующ(?:ая|ий|ее))?\.?\s*(?:сеанс|визит|приход|оплат|процедур|запис|при[её]м|посещ)',",
r"               r'\b(?:оплат|оплач|проплат|налич|перевод|итого|общ\s*:|залог|предоплат|остат|с\s+депозит)',",
r"               r'\b(?:по\s*аб|абонемент|без\s*аб|по\s*акци|аб\b|\d+\s*[сc]\s+\S+\s*/\s*\d+|\d+\s*сеанс|последний\s+сеанс)', r'\d[\d .]{3,}']",
]
lines[i:i+2]=new
open(p,'w',encoding='utf-8').write('\n'.join(lines))
