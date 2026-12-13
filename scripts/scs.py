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
    for page_text in pages:
        page_text=re.split(r'(?im)^[ \t]*En la dirección https://sede\.',page_text)[0]
        if scanned:
            page_text=re.split(r'(?im)^.{0,6}P.gina\s*\d+\s*de\s*\d+',page_text)[0]
        page_text=re.sub(r'(?im)^[ \t]*Página\s+\d+\s+de\s+\d+[ \t]*$', '',page_text)
        page_text=re.split(r'(?i)preguntas de reserva\s*:\s*\d+',page_text,maxsplit=1)[-1]
        for line in page_text.splitlines():
            line=' '.join(line.split())
            if line:
                lines.append(line)
    return '\n'.join(lines)

def parse(pdf,row):
    data=extract(pdf,row)
    keys=list(re.finditer(r'(?im)^Respuesta\s*Correcta\s*[:;.]\s*([A-H])[ \t.]*$',data))
    result=[]
    prev=0
    numbers=[]
    for key in keys:
        block=data[prev:key.start()].strip()
        prev=key.end()
        start=re.search(r'(?m)^(\d{1,3})\s*[.)-]\s*',block)
        if not start:
            print('SIN NUM',row['file'],len(result),repr(block[:95]),flush=True)
            continue
        num=int(start[1])
        body=block[start.end():]
        marks=list(re.finditer(r'(?m)^([A-H])[.)]\s*',body))
        labels=''.join(m[1] for m in marks)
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
            print('OPC',row['file'],num,labels,answer,repr(body[:80]),flush=True)
            continue
        q=body[:marks[0].start()]
        o=[body[m.end():marks[j+1].start() if j<3 else None] for j,m in enumerate(marks)]
        if not all(t.strip() for t in [q,*o]) or re.search('electrónico siguiente|Listado de preguntas definitivo|verifica_doc|REPERTORIO DEFINITIVO DE PREGUNTAS',body,re.I):
            print('TEXTO',row['file'],num,repr(body[-90:]),flush=True)
            continue
        numbers.append(num)
        result.append(dict(numero=num,q=' '.join(q.split()),o=[' '.join(t.split()) for t in o],a='ABCDEFGH'.index(answer)%4))
    if not result:
        raise ValueError('Sin preguntas')
    missing=sorted(set(range(1,max(numbers)+1))-set(numbers))
    if missing or len(result)!=len(keys) or numbers!=sorted(set(numbers)) or re.search(r'(?m)^\d+\.\s|^A\)',data[prev:]):
        row['review']=True
        print('REVISAR',row['file'],len(result),len(keys),max(numbers),missing[:30],repr(data[prev:][:100]),flush=True)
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
    if len(valid)!=len(rows):
        raise SystemExit(1)

if __name__=='__main__':
    main()
