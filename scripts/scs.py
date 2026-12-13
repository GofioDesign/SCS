"""Importa los repertorios definitivos de la convocatoria de 2022."""
import re, json, hashlib, unicodedata
from pathlib import Path
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
import requests, pymupdf

URL = 'https://www3.gobiernodecanarias.org/sanidad/scs/contenidoGenerico.jsp?idCarpeta=ef9d69bb-4e38-11ee-ad2e-999944865aa9&idDocument=e9e487c7-4e37-11ee-ad2e-999944865aa9'
OUT = Path('bancos')
OUT.mkdir(exist_ok=True)
def get(url):
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if attempt == 2:
                raise

def slug(s):
    return re.sub('[^a-z0-9]+','-',unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().lower()).strip('-')

def catalog():
    doc = BeautifulSoup(get(URL), 'html.parser')
    group = ''
    links = {}
    for el in doc.select('h3, li a[href]'):
        if el.name == 'h3':
            group = el.get_text(strip=True)
            continue
        url = urljoin(URL,el['href'])
        if not url.startswith('https://www3.gobiernodecanarias.org/sanidad/scs/content/') or '.pdf' not in url.lower():
            continue
        name = el.get_text(' ',strip=True).rstrip('. ')
        code = re.search(r'[AC][12]',group)
        prefix = (code[0] if code else 'OAP') + ('L' if 'laboral' in group.lower() else '')
        links[url] = dict(group=group,name=name,url=url,file=prefix+'-'+slug(name)+'.json')
    assert len(links)>=115 and len(set(x['file'] for x in links.values()))==len(links), [(x['group'],x['name']) for x in links.values()]
    return list(links.values())

def ocr(image):
    import subprocess
    return subprocess.check_output(['tesseract','stdin','stdout','-l','spa','--psm','6'],input=image).decode()

def extract(pdf, row):
    scanned=not pdf[1].get_text().strip()
    if scanned:
        row['ocr']=True
        with ThreadPoolExecutor(4) as pool:
            pages=list(pool.map(ocr,(page.get_pixmap(dpi=240,colorspace=pymupdf.csGRAY).tobytes() for page in list(pdf)[1:])))
    else:
        pages=[page.get_text() for page in pdf]
    lines=[]
    pages_by_line=[]
    for page_no,page_text in enumerate(pages,2 if scanned else 1):
        page_text=re.split(r'(?im)^[ \t]*En la dirección https://sede\.',page_text)[0]
        if scanned:
            page_text=re.split(r'(?im)^.{0,6}P.gina\s*\d+\s*de\s*\d+',page_text)[0]
        page_text=re.sub(r'(?im)^[ \t]*Página\s+\d+\s+de\s+\d+[ \t]*$', '',page_text)
        page_text=re.split(r'(?i)preguntas de reserva\s*:\s*\d+',page_text,maxsplit=1)[-1]
        for line in page_text.splitlines():
            line=' '.join(line.split())
            if line:
                lines.append(line)
                pages_by_line.append(page_no)
    return '\n'.join(lines),pages_by_line

def parse(pdf,row):
    import bisect
    data,pages=extract(pdf,row)
    offsets=[m.start() for m in re.finditer(r'\n',data)]
    issues=[]
    def issue(num,reason,raw,position,item=None):
        page=pages[min(bisect.bisect_left(offsets,position),len(pages)-1)]
        issues.append(dict(numero=num,page=page,reason=reason,raw=raw,item=item))
    keys=list(re.finditer(r'(?im)^Respuesta\s*Correcta\s*[:;.]\s*([A-H])[ \t.]*$',data))
    result=[]
    prev=0
    numbers=[]
    for key in keys:
        pos=prev
        block=data[pos:key.start()].strip()
        pos+=len(data[pos:key.start()])-len(data[pos:key.start()].lstrip())
        prev=key.end()
        start=re.search(r'(?m)^(\d{1,3})\s*[.,)-]\s*',block)
        if not start:
            if not block and issues and numbers and issues[-1]['numero']==numbers[-1]:
                issues[-1]['reason']+=' · clave repetida'
                issues[-1]['raw']+='\n'+key[0]
                continue
            issue(None,'Numeración no reconocida',block+'\n'+key[0],pos)
            continue
        num=int(start[1])
        body=block[start.end():]
        pos+=start.start()
        marks=list(re.finditer(r'(?m)^([A-H])[.)]\s*',body))
        labels=''.join(m[1] for m in marks)
        original=labels
        if labels not in ('ABCD','EFGH'):
            selected=[]
            for mark in marks:
                if len(selected)<4 and mark[1]=='ABCD'[len(selected)]:
                    selected.append(mark)
            if len(selected)==4:
                marks=selected
        labels=''.join(m[1] for m in marks)
        answer=key[1].upper()
        if labels not in ('ABCD','EFGH') or (answer not in labels and not (labels=='EFGH' and answer in 'ABCD')):
            issue(num,'Opciones o clave sin identificar',block+'\n'+key[0],pos)
            continue
        q=body[:marks[0].start()]
        o=[body[m.end():marks[j+1].start() if j<3 else None] for j,m in enumerate(marks)]
        if not all(t.strip() for t in [q,*o]) or re.search('electrónico siguiente|Listado de preguntas definitivo|verifica_doc|REPERTORIO DEFINITIVO DE PREGUNTAS',body,re.I):
            issue(num,'Texto incompleto o pie de página',block+'\n'+key[0],pos)
            continue
        reasons=[]
        if ',' in start[0]: reasons.append('Número con coma')
        if re.search(r'(?im)^Respuesta correcta\s*:',body): reasons.append('Comprobar clave adicional')
        if original!='ABCD': reasons.append('Etiquetas '+original+' · clave '+answer)
        if re.search(r'(?m)^\d{1,3}\.\s+',body): reasons.append('Posible pregunta adicional')
        if numbers and num!=numbers[-1]+1: reasons.append('Salto después de '+str(numbers[-1]))
        if any(len(x.strip())<2 for x in o): reasons.append('Opción muy corta')
        if len(set(o))!=4: reasons.append('Opciones repetidas')
        if row.get('ocr'): reasons.append('OCR')
        numbers.append(num)
        result.append(dict(numero=num,q=' '.join(q.split()),o=[' '.join(t.split()) for t in o],a='ABCDEFGH'.index(answer)%4))
        if reasons:
            issue(num,' · '.join(reasons),block+'\n'+key[0],pos,result[-1])
    if data[prev:].strip() and re.search(r'(?m)^\d+\.|^A\)',data[prev:]):
        issue(None,'Texto final sin clave',data[prev:],prev)
    if not result:
        raise ValueError('Sin preguntas')
    missing=sorted(set(range(1,max(numbers)+1))-set(numbers))
    if missing or len(result)!=len(keys) or numbers!=sorted(set(numbers)) or re.search(r'(?m)^\d+\.\s|^A\)',data[prev:]):
        row['review']=True
        print('REVISAR',row['file'],len(result),len(keys),max(numbers),missing[:30],repr(data[prev:][:100]),flush=True)
    for n in missing:
        if n<=max(len(keys)+5,610) and not any(x['numero']==n for x in issues):
            near=next((x for x in issues if x['numero'] and x['numero']>n),None)
            issues.append(dict(numero=n,page=near['page'] if near else 2,reason='Número ausente · comprobar en el PDF',raw='',item=None))
    row['issues']=len(issues)
    if issues:
        folder=OUT/'revision'
        folder.mkdir(exist_ok=True)
        (folder/row['file']).write_text(json.dumps(issues,ensure_ascii=False),encoding='utf8')
    return result

def download(row):
    return get(row['url'])

def main():
    rows=catalog()
    rows.sort(key=lambda r: not r['file'].startswith('C1-'))
    with ThreadPoolExecutor(4) as pool:
        jobs=[pool.submit(download,r) for r in rows]
        for row,job in zip(rows,jobs):
            try:
                raw=job.result()
                row['sha256']=hashlib.sha256(raw).hexdigest()
                with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                    bank=parse(pdf,row)
                (OUT/row['file']).write_text(json.dumps(bank,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
                row['count']=len(bank)
            except Exception as e:
                print('ERROR',row['file'],repr(e),flush=True)
    valid=[r for r in rows if r.get('count')]
    print('TOTAL',len(valid),sum(r['count'] for r in valid),flush=True)
    if valid:
        (OUT/'catalogo.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('INCIDENCIAS',sum(r.get('issues',0) for r in rows))
    for row in valid:
        items=json.loads((OUT/row['file']).read_text(encoding='utf8'))
        assert len(items)==row['count']
        assert all(q['q'] and len(q['o'])==4 and all(q['o']) and q['a'] in range(4) for q in items)
        if row.get('issues'):
            issues=json.loads((OUT/'revision'/row['file']).read_text(encoding='utf8'))
            assert len(issues)==row['issues'] and all(i['page']>=1 for i in issues)
    if len(valid)!=len(rows):
        raise SystemExit(1)

if __name__=='__main__':
    main()
