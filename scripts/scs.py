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

def parse(pdf):
    lines=[]
    for page in pdf:
        page_text=page.get_text()
        page_text=re.sub(r'(?im)^[ \t]*Página\s+\d+\s+de\s+\d+[ \t]*
        for line in page_text.splitlines():
            line=' '.join(line.split())
            if line:
                lines.append(line)
    data='\n'.join(lines)
    keys=list(re.finditer(r'(?im)^Respuesta\s*Correcta\s*:\s*([ABCD])[ \t]*$',data))
    result=[]
    prev=0
    for i,key in enumerate(keys,1):
        block=data[prev:key.start()]
        prev=key.end()
        start=re.search(r'(?m)^'+str(i)+r'\.\s*',block)
        if not start:
            raise ValueError((i,len(keys),block[:240]))
        body=block[start.end():]
        parts=[]
        for label in 'ABCD':
            match=re.search(r'(?m)^'+label+r'\)\s*',body)
            if not match:
                raise ValueError((i,len(keys),body[:300]))
            parts.append(body[:match.start()])
            body=body[match.end():]
        parts.append(body)
        q,*o=[' '.join(t.split()) for t in parts]
        body=' '.join(parts)
        if not all([q,*o]) or re.search('electrónico siguiente|Listado de preguntas definitivo|verifica_doc',body,re.I):
            raise ValueError((i,len(keys),body[-450:]))
        result.append(dict(q=q,o=o,a='ABCD'.index(key[1].upper())))
    if not keys or re.search(r'(?m)^\d+\.\s|^A\)',data[prev:]):
        raise ValueError((len(keys),data[prev:][:300]))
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
                    if not pdf[1].get_text().strip():
                        import subprocess
                        image=pdf[1].get_pixmap(dpi=240,colorspace=pymupdf.csGRAY)
                        print('OCR',row['file'],repr(subprocess.check_output(['tesseract','stdin','stdout','--psm','6'],input=image.tobytes()).decode()[:650]),flush=True)
                    if 'analisis-clinicos' in row['file']:
                        print('PAGE',repr(pdf[1].get_text()[:460]),repr(pdf[1].get_text()[-300:]),flush=True)
                    bank=parse(pdf)
                (OUT/row['file']).write_text(json.dumps(bank,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
                row['count']=len(bank)
            except Exception as e:
                print('ERROR',row['file'],repr(e),flush=True)
    valid=[r for r in rows if r.get('count')]
    print('TOTAL',len(valid),sum(r['count'] for r in valid),flush=True)
    if valid:
        (OUT/'catalogo.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    if len(valid)<105:
        raise SystemExit(1)

if __name__=='__main__':
    main()
, '',page_text)
        page_text=re.sub(r'(?ims)^[ \t]*En la dirección https://sede\..*?electrónico siguiente:\s*\S+', '',page_text)
        page_text=re.sub(r'(?ims)^[ \t]*Listado de preguntas definitivo.*?de preguntas de reserva\s*:\s*\d+', '',page_text)
        for line in page_text.splitlines():
            line=' '.join(line.split())
            if line:
                lines.append(line)
    data='\n'.join(lines)
    keys=list(re.finditer(r'(?im)^Respuesta\s*Correcta\s*:\s*([ABCD])\b',data))
    result=[]
    prev=0
    for i,key in enumerate(keys,1):
        block=data[prev:key.start()]
        prev=key.end()
        start=re.search(r'(?m)^'+str(i)+r'\.\s*',block)
        if not start:
            raise ValueError((i,len(keys),block[-320:]))
        body=block[start.end():]
        parts=re.split(r'(?m)^([ABCD])\)\s*',body)
        if parts[1::2]!=list('ABCD'):
            raise ValueError((i,len(keys),body[:350]))
        q,*o=[' '.join(t.split()) for t in parts[::2]]
        if not all([q,*o]) or re.search('electrónico siguiente|Listado de preguntas definitivo|verifica_doc',body,re.I):
            raise ValueError((i,len(keys),body[-450:]))
        result.append(dict(q=q,o=o,a='ABCD'.index(key[1].upper())))
    if not keys or re.search(r'(?m)^\d+\.\s|^A\)',data[prev:]):
        raise ValueError((len(keys),data[prev:][:300]))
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
                    if row['file'].startswith(('C1-grupo','C1-tecnica-o-superior')):
                        print('MUESTRA',row['file'],len(pdf),len(pdf[1].get_images()),repr(pdf[1].get_text()[:850]),flush=True)
                    bank=parse(pdf)
                (OUT/row['file']).write_text(json.dumps(bank,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
                row['count']=len(bank)
            except Exception as e:
                print('ERROR',row['file'],repr(e),flush=True)
    valid=[r for r in rows if r.get('count')]
    print('TOTAL',len(valid),sum(r['count'] for r in valid),flush=True)
    if valid:
        (OUT/'catalogo.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    if len(valid)<100:
        raise SystemExit(1)

if __name__=='__main__':
    main()
