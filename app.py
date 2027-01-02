import os, re, json, sqlite3, uuid, tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
import requests
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from base64 import b64decode
import hmac
from fastapi.responses import HTMLResponse, StreamingResponse
from pypdf import PdfReader
from docx import Document
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).parent
load_dotenv(BASE / '.env')
DB = Path(os.getenv('ASTRION_DB_PATH', str(BASE / 'astrion.db'))).expanduser()
DB.parent.mkdir(parents=True, exist_ok=True)
app = FastAPI(title='ASTRION AI', version='4.1.1', description='AI copilot with career intelligence')

# Private single-owner cloud gate. Set both secrets in the hosting dashboard.
@app.middleware("http")
async def astrion_cloud_guard(request: Request, call_next):
    if request.url.path == "/health" or request.url.path == "/" or request.url.path.startswith("/static/"):
        return await call_next(request)
    username = os.getenv("ASTRION_USERNAME", "").strip()
    password = os.getenv("ASTRION_PASSWORD", "")
    if not username or len(password) < 16:
        return JSONResponse({"detail": "Cloud access is not configured. Set ASTRION_USERNAME and a 16+ character ASTRION_PASSWORD."}, status_code=503)
    valid = False
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            raw = b64decode(header[6:], validate=True).decode("utf-8")
            supplied_user, supplied_password = raw.split(":", 1)
            valid = hmac.compare_digest(supplied_user, username) and hmac.compare_digest(supplied_password, password)
        except Exception:
            valid = False
    if not valid:
        return JSONResponse({"detail": "Authentication required."}, status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="ASTRION Cloud", charset="UTF-8"'})
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cache-Control"] = "no-store"
    return response
app.mount('/static', StaticFiles(directory=BASE/'static'), name='static')


def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


async def _read_upload_limited(file: UploadFile, max_bytes: int) -> bytes:
    chunks = []
    total = 0
    while True:
        chunk = await file.read(min(1024 * 1024, max_bytes + 1 - total))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(413, f'File exceeds the {max_bytes // (1024 * 1024)} MB limit.')
        chunks.append(chunk)
    return b''.join(chunks)



def init_db():
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, title TEXT, company TEXT, location TEXT, salary TEXT, url TEXT, source TEXT, description TEXT, match_score INTEGER, status TEXT DEFAULT 'Saved', created_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY CHECK(id=1), name TEXT, email TEXT, phone TEXT, location TEXT, experience TEXT, target_roles TEXT, salary TEXT, resume_text TEXT, updated_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS applications (id TEXT PRIMARY KEY, job_id TEXT, company TEXT, role TEXT, resume_version TEXT, status TEXT, notes TEXT, created_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS missions (id TEXT PRIMARY KEY, problem TEXT, domain TEXT, plan_json TEXT, status TEXT, created_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, filename TEXT, content TEXT, created_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS chat_messages (id TEXT PRIMARY KEY, role TEXT, content TEXT, created_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, action_type TEXT, payload_json TEXT, status TEXT, created_at TEXT, decided_at TEXT)''')
init_db()

class SearchIn(BaseModel):
    query: str
    location: str = 'India'
    sources: list[str] = ['greenhouse','lever','ashby']
    board_slugs: list[str] = []

class TailorIn(BaseModel):
    job_title: str
    company: str = ''
    job_description: str
    resume_text: Optional[str] = None

class ProfileIn(BaseModel):
    name: str = ''; email: str = ''; phone: str = ''; location: str = 'India'
    experience: str = ''; target_roles: str = ''; salary: str = ''; resume_text: str = ''

class SaveJobIn(BaseModel):
    title: str; company: str = ''; location: str = ''; salary: str = ''; url: str = ''; source: str = ''; description: str = ''; match_score: int = 0

class ApplicationIn(BaseModel):
    job_id: str = ''; company: str = ''; role: str = ''; resume_version: str = ''; status: str = 'Prepared'; notes: str = ''

class MissionIn(BaseModel):
    problem: str
    context: str = ''
    allow_web_research: bool = True


def ai_configured() -> bool:
    # Free-tier providers only. OpenAI/paid endpoints are deliberately not used.
    return bool(os.getenv('GROQ_API_KEY', '').strip() or os.getenv('GEMINI_API_KEY', '').strip())


def _groq_chat(prompt: str, system: str = 'You are ASTRION AI, an accurate career and productivity copilot.') -> Optional[str]:
    key = os.getenv('GROQ_API_KEY', '').strip()
    if not key:
        return None
    model = os.getenv('GROQ_MODEL', 'openai/gpt-oss-20b').strip()
    try:
        r = requests.post('https://api.groq.com/openai/v1/chat/completions',
            headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
            json={'model': model, 'messages': [{'role':'system','content':system},
                {'role':'user','content':prompt}], 'temperature':0.3, 'max_tokens':4096},
            timeout=60)
        if not r.ok:
            raise RuntimeError(f'Groq API error ({r.status_code}): {r.text[:240]}')
        answer = r.json().get('choices',[{}])[0].get('message',{}).get('content','')
        return answer.strip() or None
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        raise HTTPException(502, f'Groq provider failed: {str(exc)[:300]}')


def llm(prompt: str):
    system = ('You are ASTRION AI, an accurate career and productivity copilot. '
              'Never invent credentials, employers, dates, metrics, tools, or qualifications. '
              'Clearly mark suggested edits.')
    # Groq is the preferred fast free-tier provider. Gemini is the free-tier backup.
    groq_key = os.getenv('GROQ_API_KEY', '').strip()
    if groq_key:
        try:
            answer = _groq_chat(prompt, system)
            if answer:
                return answer
        except HTTPException:
            if not os.getenv('GEMINI_API_KEY', '').strip():
                raise
    gemini_key = os.getenv('GEMINI_API_KEY', '').strip()
    if gemini_key:
        model = os.getenv('GEMINI_MODEL', 'gemini-3.8-flash').strip()
        url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
        try:
            r = requests.post(url, headers={'x-goog-api-key': gemini_key,
                'Content-Type':'application/json'},
                json={'systemInstruction':{'parts':[{'text':system}]},
                      'contents':[{'role':'user','parts':[{'text':prompt}]}],
                      'generationConfig':{'temperature':0.3,'maxOutputTokens':4096}}, timeout=90)
            if not r.ok:
                detail=''
                try: detail=r.json().get('error',{}).get('message','')
                except Exception: pass
                raise HTTPException(502, f'Gemini API error ({r.status_code}): {detail[:300] or "request failed"}')
            parts=r.json().get('candidates',[{}])[0].get('content',{}).get('parts',[])
            answer=''.join(x.get('text','') for x in parts if isinstance(x,dict))
            if not answer.strip():
                raise HTTPException(502,'Gemini returned an empty response. Check free-tier quota.')
            return answer.strip()
        except HTTPException:
            raise
        except requests.RequestException as exc:
            raise HTTPException(502, f'Gemini connection failed: {type(exc).__name__}')
    return None


@app.get('/', response_class=HTMLResponse)
def home(): return (BASE/'static/index.html').read_text(encoding='utf-8')

@app.get('/api/status')
def status():
    return {'app':'ASTRION AI','version':'4.1.1','ai_configured':ai_configured(),'search_configured':bool(os.getenv('TAVILY_API_KEY')),'career_engine':True,'database':'SQLite (configured storage path)','documents':True,'mission_execution':True,'browser_voice':ai_configured(),'realtime_voice':False,'voice_mode':'browser_speech+groq_gemini_stream','ai_provider':'Groq free-tier primary / Gemini free-tier fallback','paid_providers_disabled':True}

@app.post('/api/profile')
def save_profile(p: ProfileIn):
    with db() as c:
        c.execute('''INSERT INTO profile(id,name,email,phone,location,experience,target_roles,salary,resume_text,updated_at) VALUES(1,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,email=excluded.email,phone=excluded.phone,location=excluded.location,experience=excluded.experience,target_roles=excluded.target_roles,salary=excluded.salary,resume_text=excluded.resume_text,updated_at=excluded.updated_at''',(p.name,p.email,p.phone,p.location,p.experience,p.target_roles,p.salary,p.resume_text,datetime.now(timezone.utc).isoformat()))
    return {'saved':True}

@app.get('/api/profile')
def get_profile():
    with db() as c: row=c.execute('SELECT * FROM profile WHERE id=1').fetchone()
    return dict(row) if row else {}

@app.post('/api/jobs/search')
def search_jobs(q: SearchIn):
    jobs=[]; errors=[]; query=q.query.lower().strip()
    # These are public, published job-board feeds. Board slugs are company-specific.
    for slug in q.board_slugs[:20]:
        for src in q.sources:
            try:
                if src=='greenhouse':
                    data=requests.get(f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true',timeout=15).json()
                    for j in data.get('jobs',[]):
                        title=j.get('title',''); loc=(j.get('location') or {}).get('name',''); desc=re.sub('<[^>]+>',' ',j.get('content') or '')
                        if query in (title+' '+desc+' '+loc).lower(): jobs.append({'title':title,'company':slug,'location':loc,'salary':'','url':j.get('absolute_url',''),'source':'Greenhouse','description':desc[:12000]})
                elif src=='lever':
                    data=requests.get(f'https://api.lever.co/v0/postings/{slug}?mode=json',timeout=15).json()
                    for j in data if isinstance(data,list) else []:
                        title=j.get('text',''); cat=j.get('categories') or {}; loc=cat.get('location',''); desc=j.get('descriptionPlain','')
                        if query in (title+' '+desc+' '+loc).lower(): jobs.append({'title':title,'company':slug,'location':loc,'salary':'','url':j.get('hostedUrl',''),'source':'Lever','description':desc[:12000]})
                elif src=='ashby':
                    data=requests.get(f'https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true',timeout=15).json()
                    for j in data.get('jobs',[]):
                        title=j.get('title',''); loc=j.get('location',''); desc=j.get('descriptionPlain',''); comp=j.get('compensation') or {}
                        if query in (title+' '+desc+' '+loc).lower(): jobs.append({'title':title,'company':slug,'location':loc,'salary':str(comp.get('summary','')),'url':j.get('jobUrl',''),'source':'Ashby','description':desc[:12000]})
            except Exception as e: errors.append(f'{src}/{slug}: {str(e)[:160]}')
    # Optional broad web discovery through Tavily; returns links/snippets for manual verification.
    if os.getenv('TAVILY_API_KEY'):
        try:
            r=requests.post('https://api.tavily.com/search',json={'api_key':os.getenv('TAVILY_API_KEY'),'query':f'{q.query} jobs {q.location} careers','search_depth':'advanced','max_results':8,'include_answer':False},timeout=30); r.raise_for_status()
            for x in r.json().get('results',[]): jobs.append({'title':x.get('title','Job listing to verify'),'company':'See source','location':q.location,'salary':'Not stated','url':x.get('url',''),'source':'Web search','description':x.get('content','')[:3000]})
        except Exception as e: errors.append('Tavily: '+str(e)[:160])
    # deduplicate by URL
    seen=set(); unique=[]
    for j in jobs:
        u=j.get('url')
        if u and u not in seen: seen.add(u); unique.append(j)
    return {'count':len(unique),'jobs':unique[:100],'errors':errors,'note':'Search is limited to supplied company ATS board slugs plus configured Tavily results; verify each vacancy on the employer site.'}


@app.post('/api/profile/upload-cv')
async def upload_cv(file: UploadFile = File(...)):
    name=(file.filename or '').lower()
    raw=await _read_upload_limited(file, 12*1024*1024)
    try:
        if name.endswith('.pdf'):
            import io
            reader=PdfReader(io.BytesIO(raw)); content='\n'.join(page.extract_text() or '' for page in reader.pages)
        elif name.endswith('.docx'):
            import io
            doc=Document(io.BytesIO(raw)); content='\n'.join(p.text for p in doc.paragraphs)
        elif name.endswith(('.txt','.md')): content=raw.decode('utf-8',errors='replace')
        else: raise HTTPException(415,'Supported CV formats: PDF, DOCX, TXT, MD.')
        if not content.strip(): raise HTTPException(422,'No selectable text found. For scanned PDFs, OCR is not included yet; paste the CV text instead.')
        profile=get_profile(); profile.pop('id',None); profile.pop('updated_at',None)
        profile['resume_text']=content
        save_profile(ProfileIn(**{k:v for k,v in profile.items() if k in ProfileIn.model_fields}))
        return {'uploaded':True,'characters':len(content),'filename':file.filename}
    except HTTPException: raise
    except Exception as e: raise HTTPException(400,f'Could not read CV: {e}')

@app.post('/api/career/match')
def match_job(p: TailorIn):
    profile=get_profile(); resume=p.resume_text or profile.get('resume_text','')
    if not resume: raise HTTPException(400,'Upload or paste your CV in Profile first.')
    prompt=f'''Compare this candidate resume with the job. Return JSON with keys match_score (0-100), matching_skills, missing_or_weak_requirements, truthful_resume_edits, risk_flags, tailored_summary, interview_questions. Do not invent experience.\nROLE: {p.job_title}\nCOMPANY: {p.company}\nJOB DESCRIPTION: {p.job_description[:14000]}\nRESUME: {resume[:14000]}'''
    result=llm(prompt)
    if result: return {'ai_generated':True,'analysis':result}
    # Deterministic offline fallback; transparent, keyword-only, not an AI judgement.
    words=lambda s:set(re.findall(r'[a-zA-Z][a-zA-Z0-9+#.-]{2,}',s.lower()))
    rw=words(resume); jw=words(p.job_description); common=sorted(rw & jw)
    score=round(100*len(common)/max(1,min(len(jw),35)))
    return {'ai_generated':False,'analysis':{'match_score':min(score,100),'matching_terms':common[:40],'missing_terms':sorted(jw-rw)[:40],'note':'Offline keyword estimate only. Configure OPENAI_API_KEY for semantic analysis and tailored content.'}}

@app.post('/api/career/tailor')
def tailor_cv(p: TailorIn):
    profile=get_profile(); resume=p.resume_text or profile.get('resume_text','')
    if not resume: raise HTTPException(400,'Save your base CV in Profile first.')
    prompt=f'''Tailor the CV for this role. Return a complete clean ATS-friendly resume in Markdown, then a separate section titled CHANGE NOTES. Preserve all factual details and dates. Never invent metrics, certifications, tools, employers, education, or achievements. If a requirement is not supported by the resume, do not claim it. Use placeholders only where essential.\nJOB TITLE: {p.job_title}\nCOMPANY: {p.company}\nJOB DESCRIPTION: {p.job_description[:14000]}\nBASE RESUME: {resume[:14000]}'''
    result=llm(prompt)
    if result: return {'ai_generated':True,'tailored_cv':result}
    return {'ai_generated':False,'tailored_cv':'AI key not configured. Add GEMINI_API_KEY or OPENAI_API_KEY to enable tailored resume generation. Your base CV has not been changed.','job_title':p.job_title}

@app.post('/api/jobs/save')
def save_job(j: SaveJobIn):
    jid=str(uuid.uuid4())
    with db() as c: c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)',(jid,j.title,j.company,j.location,j.salary,j.url,j.source,j.description,j.match_score,'Saved',datetime.now(timezone.utc).isoformat()))
    return {'saved':True,'id':jid}

@app.get('/api/jobs/saved')
def saved_jobs():
    with db() as c: rows=c.execute('SELECT * FROM jobs ORDER BY created_at DESC').fetchall()
    return [dict(r) for r in rows]

@app.post('/api/applications')
def create_application(a: ApplicationIn):
    aid=str(uuid.uuid4())
    with db() as c: c.execute('INSERT INTO applications VALUES(?,?,?,?,?,?,?,?)',(aid,a.job_id,a.company,a.role,a.resume_version,a.status,a.notes,datetime.now(timezone.utc).isoformat()))
    return {'created':True,'id':aid}

@app.get('/api/applications')
def list_applications():
    with db() as c: rows=c.execute('SELECT * FROM applications ORDER BY created_at DESC').fetchall()
    return [dict(r) for r in rows]


@app.post('/api/voice/stream')
def voice_stream(payload: dict):
    """Fast interview answer stream. Free Groq first, free Gemini fallback."""
    prompt = str(payload.get('message', '')).strip()
    if not prompt:
        raise HTTPException(400, 'Message required')
    profile = get_profile() or {}
    cv = str(profile.get('resume_text') or '')[:1800]
    role = str(payload.get('role') or profile.get('target_roles') or 'Operations / Technical Operations').strip()[:180]
    company = str(payload.get('company') or '').strip()[:120]
    jd = str(payload.get('job_description') or '')[:700]
    language = str(payload.get('language') or 'English').strip()[:50]
    context = {'candidate_experience':str(profile.get('experience') or '')[:700],
        'candidate_location':str(profile.get('location') or '')[:120],
        'target_roles':str(profile.get('target_roles') or '')[:300], 'saved_cv':cv}
    system = ('You are ASTRION Advanced Interview Copilot. Give an immediate, natural spoken interview answer in '
        + language + '. Use advanced, professional English when English is selected; preserve Hindi/Hinglish when selected. '
        'Start with the answer. Aim for 25-40 words; follow-ups 12-22 words. Ground candidate claims only in supplied CV/profile. '
        'Never invent employers, tools, certifications, dates, metrics or responsibilities. If experience is not evidenced, '
        'state the transferable experience honestly. For safety-critical questions, recommend SOPs and escalation. Plain text only.')
    user_prompt = (f'ROLE: {role}\nCOMPANY: {company or "Not specified"}\nJD: {jd or "Not supplied"}\n'
        f'CANDIDATE: {json.dumps(context,ensure_ascii=False)}\nINTERVIEWER QUESTION: {prompt}\n'
        'Return only the concise answer the candidate can say aloud.')
    groq_key = os.getenv('GROQ_API_KEY','').strip()
    gemini_key = os.getenv('GEMINI_API_KEY','').strip()
    if not groq_key and not gemini_key:
        raise HTTPException(503,'No free AI provider configured. Add GROQ_API_KEY or GEMINI_API_KEY privately.')

    def events():
        full=[]
        provider='Groq' if groq_key else 'Gemini'
        upstream=None
        try:
            if groq_key:
                model=os.getenv('GROQ_VOICE_MODEL',os.getenv('GROQ_MODEL','openai/gpt-oss-20b')).strip()
                upstream=requests.post('https://api.groq.com/openai/v1/chat/completions',
                    headers={'Authorization':f'Bearer {groq_key}','Content-Type':'application/json'},
                    json={'model':model,'messages':[{'role':'system','content':system},
                        {'role':'user','content':user_prompt}],'temperature':0.1,'max_tokens':150,'stream':True},
                    stream=True,timeout=(5,35))
                if not upstream.ok:
                    detail=upstream.text[:220]; code=upstream.status_code; upstream.close(); upstream=None
                    if gemini_key:
                        provider='Gemini'
                    else:
                        yield 'data: '+json.dumps({'error':f'Groq API error ({code}): {detail}'})+'\n\n'
                        return
            if upstream is None and gemini_key:
                model=os.getenv('ASTRION_VOICE_MODEL') or os.getenv('GEMINI_MODEL') or 'gemini-3.8-flash'
                url=f'https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse'
                upstream=requests.post(url,headers={'x-goog-api-key':gemini_key,'Content-Type':'application/json'},
                    json={'systemInstruction':{'parts':[{'text':system}]},
                        'contents':[{'role':'user','parts':[{'text':user_prompt}]}],
                        'generationConfig':{'temperature':0.1,'maxOutputTokens':150,'candidateCount':1}},
                    stream=True,timeout=(5,45))
                if not upstream.ok:
                    detail=''
                    try: detail=upstream.json().get('error',{}).get('message','')
                    except Exception: pass
                    code=upstream.status_code; upstream.close()
                    yield 'data: '+json.dumps({'error':f'Gemini API error ({code}): {detail[:220] or "request failed"}'})+'\n\n'
                    return
            yield 'data: '+json.dumps({'provider':provider})+'\n\n'
            for line in upstream.iter_lines(decode_unicode=True,chunk_size=1):
                if not line or not line.startswith('data:'): continue
                raw=line[5:].strip()
                if not raw or raw=='[DONE]': continue
                try: item=json.loads(raw)
                except Exception: continue
                if provider=='Groq':
                    delta=item.get('choices',[{}])[0].get('delta',{}).get('content') or ''
                else:
                    delta=''.join(p.get('text','') for c in item.get('candidates',[])
                        for p in c.get('content',{}).get('parts',[]))
                if delta:
                    full.append(delta)
                    yield 'data: '+json.dumps({'delta':delta},ensure_ascii=False)+'\n\n'
            answer=''.join(full).strip()
            if answer:
                with db() as c:
                    now=datetime.now(timezone.utc).isoformat()
                    c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'user',prompt,now))
                    c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'assistant',answer,now))
            yield 'data: {"done":true}\n\n'
        except Exception as exc:
            yield 'data: '+json.dumps({'error':f'{provider} voice stream failed: {type(exc).__name__}: {str(exc)[:180]}'},ensure_ascii=False)+'\n\n'
        finally:
            if upstream is not None: upstream.close()
    return StreamingResponse(events(),media_type='text/event-stream',
        headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no','Connection':'keep-alive'})


@app.post('/api/chat/stream')
def chat_stream(payload: dict):
    prompt = str(payload.get('message', '')).strip()
    if not prompt:
        raise HTTPException(400, 'Message required')
    gemini_key = os.getenv('GEMINI_API_KEY', '').strip()
    if not gemini_key:
        answer = llm(prompt) or 'AI is not connected. Configure GEMINI_API_KEY in the hosting environment.'
        def fallback_events():
            yield 'data: ' + json.dumps({'delta': answer}, ensure_ascii=False) + '\n\n'
            yield 'data: {"done":true}\n\n'
        with db() as c:
            now = datetime.now(timezone.utc).isoformat()
            c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'user',prompt,now))
            c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'assistant',answer,now))
        return StreamingResponse(fallback_events(), media_type='text/event-stream',
                                 headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no'})
    model = os.getenv('GEMINI_MODEL', 'gemini-3.8-flash').strip()
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse'
    try:
        upstream = requests.post(
            url,
            headers={'x-goog-api-key':gemini_key,'Content-Type':'application/json'},
            json={
                'systemInstruction': {'parts':[{'text':'You are ASTRION AI, a fast, accurate career and productivity copilot. Lead with the direct answer. Be concise unless detail is requested. Never invent facts, credentials, dates, or actions.'}]},
                'contents':[{'role':'user','parts':[{'text':prompt}]}],
                'generationConfig':{'temperature':0.3,'maxOutputTokens':1800}
            },
            stream=True, timeout=(10,90)
        )
        if not upstream.ok:
            detail=''
            try: detail=upstream.json().get('error',{}).get('message','')
            except Exception: pass
            upstream.close()
            raise HTTPException(502, f'Gemini stream error ({upstream.status_code}): {detail[:250] or "request failed"}')
    except HTTPException:
        raise
    except requests.RequestException as exc:
        raise HTTPException(502, f'Gemini connection failed: {type(exc).__name__}')
    def events():
        full=[]
        try:
            for line in upstream.iter_lines(decode_unicode=True):
                if not line or not line.startswith('data:'):
                    continue
                raw=line[5:].strip()
                if not raw or raw=='[DONE]':
                    continue
                try: item=json.loads(raw)
                except Exception: continue
                delta=''.join(part.get('text','') for candidate in item.get('candidates',[])
                              for part in candidate.get('content',{}).get('parts',[]))
                if delta:
                    full.append(delta)
                    yield 'data: '+json.dumps({'delta':delta},ensure_ascii=False)+'\n\n'
            answer=''.join(full).strip()
            if answer:
                with db() as c:
                    now=datetime.now(timezone.utc).isoformat()
                    c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'user',prompt,now))
                    c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'assistant',answer,now))
            yield 'data: {"done":true}\n\n'
        except Exception as exc:
            yield 'data: '+json.dumps({'error':str(exc)[:200]})+'\n\n'
        finally:
            upstream.close()
    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no','Connection':'keep-alive'})


@app.post('/api/chat')
def chat(payload: dict):
    prompt=payload.get('message','').strip()
    if not prompt: raise HTTPException(400,'Message required')
    result=llm(prompt)
    answer=result or 'AI is not connected yet. Configure GEMINI_API_KEY or OPENAI_API_KEY in the hosting environment. Offline career tracking remains available.'
    with db() as c:
        c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'user',prompt,datetime.now(timezone.utc).isoformat()))
        c.execute('INSERT INTO chat_messages(id,role,content,created_at) VALUES(?,?,?,?)',(str(uuid.uuid4()),'assistant',answer,datetime.now(timezone.utc).isoformat()))
    return {'answer':answer}



# ASTRION's problem-first orchestration layer. It proposes a plan, uses only
# read-only research automatically, and keeps consequential actions approval-gated.
CAPABILITIES = [
    {'id':'web_research','label':'Web research','mode':'read-only','description':'Search public web sources and return linked evidence.'},
    {'id':'career_profile','label':'Career profile','mode':'read-only','description':'Use the candidate profile and saved CV.'},
    {'id':'job_discovery','label':'Job discovery','mode':'read-only','description':'Search configured public ATS feeds and job sources.'},
    {'id':'cv_tailoring','label':'CV tailoring','mode':'draft-only','description':'Create a role-specific draft without changing verified facts.'},
    {'id':'application_submit','label':'Submit application','mode':'approval-required','description':'Never submit without explicit per-application user approval.'},
    {'id':'email_send','label':'Send email','mode':'approval-required','description':'Prepare drafts; sending requires explicit approval and a connected mail account.'},
    {'id':'device_control','label':'Device control','mode':'permission-required','description':'Use only explicitly granted device permissions.'},
    {'id':'document_intelligence','label':'Document intelligence','mode':'local-data','description':'Extract supported document text and answer questions grounded in uploaded documents.'},
    {'id':'realtime_voice','label':'Realtime voice','mode':'permission-required','description':'Use browser microphone only after an explicit user gesture and permission.'},
    {'id':'meeting_transcription','label':'Meeting transcription','mode':'permission-required','description':'Transcribe an explicitly user-started microphone recording; no system audio capture.'},
    {'id':'mission_execution','label':'Mission execution','mode':'approval-gated','description':'Research and prepare a solution; external side effects are not executed by this build.'},
]

def classify_problem(text: str) -> str:
    t=text.lower()
    rules=[('career',['job','vacancy','resume','cv','career','salary','interview','apply','employment']),('research',['research','compare','analyse','analysis','find out','investigate']),('documents',['pdf','document','excel','word','file','contract']),('productivity',['schedule','meeting','reminder','email','task','plan'])]
    for domain, words in rules:
        if any(w in t for w in words): return domain
    return 'general'

@app.get('/api/capabilities')
def capabilities():
    return {'capabilities':CAPABILITIES,'principles':['problem-first routing','source-backed research','truth-preserving documents','approval before external side effects','traceable mission history']}

@app.post('/api/mission/plan')
def plan_mission(m: MissionIn):
    problem=m.problem.strip()
    if len(problem)<5: raise HTTPException(400,'Describe the problem in a little more detail.')
    domain=classify_problem(problem)
    profile=get_profile() if domain=='career' else {}
    system='You are ASTRION Mission Architect. Create a safe, practical plan. Never invent facts. Distinguish verified facts, assumptions and missing information. External side effects (submit job applications, send messages, spend money, delete/change data, access devices) must be approval-gated. Return strict JSON with keys: mission_title, domain, outcome, assumptions, missing_information, steps (array of objects with title, action, tool, approval_required), risks, success_checks.'
    prompt=f"PROBLEM: {problem}\nUSER CONTEXT: {m.context[:4000]}\nKNOWN CAREER PROFILE: {json.dumps({k:profile.get(k) for k in ['experience','target_roles','salary','location'] if profile.get(k)}) if profile else 'Not requested'}\nAVAILABLE CAPABILITIES: {json.dumps(CAPABILITIES)}"
    raw=llm(prompt)
    if raw:
        try:
            cleaned=raw.strip().removeprefix('```json').removesuffix('```').strip()
            plan=json.loads(cleaned)
        except Exception:
            plan={'mission_title':'Solve the stated problem','domain':domain,'outcome':'A verified, actionable solution','assumptions':[],'missing_information':['AI returned a non-structured plan; review the suggested workflow.'],'steps':[{'title':'Clarify and research','action':'Gather evidence and identify options.','tool':'web_research','approval_required':False},{'title':'Prepare solution','action':'Create a draft and validate it.','tool':'assistant','approval_required':False},{'title':'Confirm consequential action','action':'Ask the user before any external submission or communication.','tool':'approval_gate','approval_required':True}],'risks':['Do not submit, send, purchase or change anything without approval.'],'success_checks':['Evidence linked','Output reviewed','User approved any external action']}
    else:
        plan={'mission_title':'Solve: '+problem[:70],'domain':domain,'outcome':'A practical, evidence-backed result with clear next actions.','assumptions':[],'missing_information':['Connect an AI API for full multi-step reasoning.'],'steps':[{'title':'Understand the outcome','action':'Break the request into requirements, constraints and success criteria.','tool':'problem_router','approval_required':False},{'title':'Gather evidence','action':'Use available public research and connected sources; cite each important claim.','tool':'web_research','approval_required':False},{'title':'Prepare deliverable','action':'Create a draft, plan or analysis and check it against the original request.','tool':'assistant','approval_required':False},{'title':'Approval checkpoint','action':'Ask before submitting applications, sending messages, spending money or changing external data.','tool':'approval_gate','approval_required':True}],'risks':['Offline plan only: semantic reasoning and tool execution require configured provider credentials.'],'success_checks':['Output addresses the original problem','Facts are sourced or labelled uncertain','External actions remain under user control']}
    mid=str(uuid.uuid4())
    with db() as c: c.execute('INSERT INTO missions VALUES(?,?,?,?,?,?)',(mid,problem,domain,json.dumps(plan,ensure_ascii=False),'Planned',datetime.now(timezone.utc).isoformat()))
    return {'mission_id':mid,'status':'Planned','plan':plan,'capabilities':CAPABILITIES}

@app.get('/api/missions')
def list_missions():
    with db() as c: rows=c.execute('SELECT id,problem,domain,status,created_at FROM missions ORDER BY created_at DESC LIMIT 50').fetchall()
    return [dict(r) for r in rows]

@app.post('/api/research')
def research(payload: dict):
    query=(payload.get('query') or '').strip()
    if not query: raise HTTPException(400,'Research query required')
    key=os.getenv('TAVILY_API_KEY')
    if not key: return {'configured':False,'query':query,'results':[],'message':'Web research requires TAVILY_API_KEY. No web results have been fabricated.'}
    try:
        r=requests.post('https://api.tavily.com/search',json={'api_key':key,'query':query,'search_depth':'advanced','max_results':8,'include_answer':True},timeout=35); r.raise_for_status(); data=r.json()
        return {'configured':True,'query':query,'answer':data.get('answer',''),'results':[{'title':x.get('title'),'url':x.get('url'),'content':x.get('content'),'score':x.get('score')} for x in data.get('results',[])]}
    except Exception as e: raise HTTPException(502,'Research provider error: '+str(e)[:180])



@app.post('/api/admin/import-database')
async def import_database(request: Request, file: UploadFile = File(...)):
    migration_token = os.getenv('ASTRION_MIGRATION_TOKEN', '').strip()
    supplied_token = request.headers.get('x-astrion-migration-token', '') if request else ''
    if not migration_token:
        raise HTTPException(404, 'Database migration is disabled.')
    if not hmac.compare_digest(supplied_token, migration_token):
        raise HTTPException(403, 'Invalid migration token.')
    raw = await file.read(25 * 1024 * 1024 + 1)
    if len(raw) > 25 * 1024 * 1024:
        raise HTTPException(413, 'Database file exceeds 25 MB.')
    if not raw.startswith(b'SQLite format 3\x00'):
        raise HTTPException(400, 'Uploaded file is not a SQLite database.')
    temp_db = DB.parent / ('.astrion-import-' + str(uuid.uuid4()) + '.db')
    try:
        temp_db.write_bytes(raw)
        check = sqlite3.connect(str(temp_db))
        try:
            integrity = check.execute('PRAGMA integrity_check').fetchone()[0]
            tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {'jobs','profile','applications','missions','documents','chat_messages','approvals'}
            if integrity != 'ok' or not required.issubset(tables):
                raise HTTPException(400, 'Database validation failed; existing cloud data was not changed.')
        finally:
            check.close()
        current = sqlite3.connect(str(DB))
        try:
            existing_tables = [r[0] for r in current.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            existing_rows = 0
            for table in existing_tables:
                safe = table.replace('"','""')
                existing_rows += current.execute(f'SELECT COUNT(*) FROM "{safe}"').fetchone()[0]
            if existing_rows:
                raise HTTPException(409, 'Cloud database already contains data. Import was refused to prevent overwrite.')
        finally:
            current.close()
        os.replace(str(temp_db), str(DB))
        return {'ok': True, 'message': 'Database imported and integrity verified. Remove ASTRION_MIGRATION_TOKEN from hosting environment now.'}
    finally:
        try:
            temp_db.unlink(missing_ok=True)
        except Exception:
            pass


@app.get('/health')
def health(): return {'ok':True}

# ---- ASTRION Ultimate modules: execution, memory, documents, approvals, voice ----
class ApprovalIn(BaseModel):
    action_type: str
    payload: dict = {}

class ApprovalDecision(BaseModel):
    decision: str

class ApplicationDraftIn(BaseModel):
    job_title: str
    company: str = ''
    job_description: str
    tone: str = 'professional'

@app.get('/api/memory')
def get_memory():
    with db() as c:
        rows=c.execute('SELECT role,content,created_at FROM chat_messages ORDER BY created_at DESC LIMIT 40').fetchall()
    return {'messages':[dict(r) for r in reversed(rows)]}

@app.delete('/api/memory')
def clear_memory():
    with db() as c: c.execute('DELETE FROM chat_messages')
    return {'cleared':True}

@app.post('/api/mission/execute')
def execute_mission(m: MissionIn):
    problem=m.problem.strip()
    if len(problem)<5: raise HTTPException(400,'Describe the problem in a little more detail.')
    domain=classify_problem(problem); evidence=[]; research_answer=''
    key=os.getenv('TAVILY_API_KEY')
    if m.allow_web_research and key:
        try:
            rr=requests.post('https://api.tavily.com/search',json={'api_key':key,'query':problem,'search_depth':'advanced','max_results':8,'include_answer':True},timeout=35)
            rr.raise_for_status(); rd=rr.json(); research_answer=rd.get('answer','')
            evidence=[{'title':x.get('title',''),'url':x.get('url',''),'content':x.get('content','')[:1800]} for x in rd.get('results',[])]
        except Exception as e: evidence=[{'error':'Research provider unavailable: '+str(e)[:140]}]
    profile=get_profile() if domain=='career' else {}
    prompt=("Solve the user's problem as ASTRION AI. Be practical and outcome-focused. Separate verified evidence, assumptions and unknowns. Cite sources by URL when supplied. Never fabricate vacancies, salaries, credentials, dates or completed actions. Do not claim to have submitted anything. Ask for approval before external side effects. Return: executive_summary, findings, recommended_actions, risks, missing_information, success_checks.\n"
            f"PROBLEM: {problem}\nCONTEXT: {m.context[:5000]}\nCAREER PROFILE: {json.dumps({k:profile.get(k) for k in ['experience','target_roles','salary','location'] if profile.get(k)}) if profile else 'Not applicable'}\nWEB ANSWER: {research_answer}\nSOURCES: {json.dumps(evidence,ensure_ascii=False)[:14000]}")
    answer=llm(prompt) if ai_configured() else None
    result={'domain':domain,'answer':answer or 'Mission execution needs GEMINI_API_KEY or OPENAI_API_KEY for reasoning. Research evidence, if available, is attached below. No external action was taken.','sources':evidence,'ai_configured':ai_configured(),'research_configured':bool(key),'external_actions_executed':False}
    mid=str(uuid.uuid4())
    with db() as c: c.execute('INSERT INTO missions VALUES(?,?,?,?,?,?)',(mid,problem,domain,json.dumps(result,ensure_ascii=False),'Executed' if answer else 'Evidence gathered',datetime.now(timezone.utc).isoformat()))
    result['mission_id']=mid
    return result

@app.post('/api/career/application-draft')
def application_draft(p: ApplicationDraftIn):
    profile=get_profile(); resume=profile.get('resume_text','')
    if not resume: raise HTTPException(400,'Upload or save your base CV first.')
    prompt=("Prepare an application pack for the candidate and role. Return: (1) concise tailored cover letter, (2) short answer to why this role/company, (3) key form-field answers based only on known facts, (4) missing facts as questions/placeholders. Never invent details, availability, salary or experience. "
            f"Tone: {p.tone}.\nROLE: {p.job_title}\nCOMPANY: {p.company}\nJOB DESCRIPTION: {p.job_description[:12000]}\nCANDIDATE PROFILE: {json.dumps({k:profile.get(k) for k in ['name','experience','target_roles','salary','location']})}\nCV: {resume[:12000]}")
    result=llm(prompt)
    if not result: raise HTTPException(503,'Application pack generation needs GEMINI_API_KEY or OPENAI_API_KEY. The job and CV are not changed.')
    return {'draft':result,'requires_user_review':True,'submitted':False}

@app.post('/api/documents/upload')
async def upload_document(file: UploadFile = File(...)):
    filename=(file.filename or 'document').lower(); raw=await _read_upload_limited(file, 15*1024*1024)
    try:
        import io
        if filename.endswith('.pdf'): content='\n'.join(page.extract_text() or '' for page in PdfReader(io.BytesIO(raw)).pages)
        elif filename.endswith('.docx'): content='\n'.join(p.text for p in Document(io.BytesIO(raw)).paragraphs)
        elif filename.endswith(('.txt','.md','.csv')): content=raw.decode('utf-8',errors='replace')
        else: raise HTTPException(415,'Supported formats: PDF, DOCX, TXT, MD, CSV.')
        if not content.strip(): raise HTTPException(422,'No selectable text found. Scanned-PDF OCR is not enabled.')
        did=str(uuid.uuid4())
        with db() as c: c.execute('INSERT INTO documents VALUES(?,?,?,?)',(did,file.filename or 'document',content,datetime.now(timezone.utc).isoformat()))
        return {'document_id':did,'filename':file.filename,'characters':len(content),'stored_locally':True}
    except HTTPException: raise
    except Exception as e: raise HTTPException(400,'Could not read document: '+str(e)[:160])

@app.get('/api/documents')
def list_documents():
    with db() as c: rows=c.execute('SELECT id,filename,created_at,length(content) AS characters FROM documents ORDER BY created_at DESC').fetchall()
    return [dict(r) for r in rows]

@app.post('/api/documents/ask')
def ask_documents(payload: dict):
    question=(payload.get('question') or '').strip(); ids=payload.get('document_ids') or []
    if not question: raise HTTPException(400,'Question required.')
    with db() as c:
        if ids:
            marks=','.join('?' for _ in ids); rows=c.execute(f'SELECT filename,content FROM documents WHERE id IN ({marks})',ids[:20]).fetchall()
        else: rows=c.execute('SELECT filename,content FROM documents ORDER BY created_at DESC LIMIT 5').fetchall()
    if not rows: raise HTTPException(404,'Upload a document first.')
    context='\n\n'.join(f"DOCUMENT: {r['filename']}\n{r['content'][:16000]}" for r in rows)
    result=llm(f'Answer the question using only the supplied documents. Identify the document used. If the answer is absent, say so.\nQUESTION: {question}\nDOCUMENTS:\n{context[:50000]}')
    if not result: raise HTTPException(503,'Document Q&A needs GEMINI_API_KEY or OPENAI_API_KEY. Uploads remain stored locally.')
    return {'answer':result,'documents':[r['filename'] for r in rows]}

@app.post('/api/realtime/client-secret')
def realtime_client_secret():
    key=os.getenv('OPENAI_API_KEY')
    if not key: raise HTTPException(503,'Realtime voice requires OPENAI_API_KEY.')
    body={'expires_after':{'anchor':'created_at','seconds':600},'session':{'type':'realtime','model':os.getenv('OPENAI_REALTIME_MODEL','gpt-realtime-2.1'),'instructions':'You are ASTRION, a helpful personal AI copilot. Be concise, accurate, and ask before consequential actions. Do not claim to monitor or record anything unless the user explicitly starts it.','audio':{'input':{'transcription':{'model':'gpt-live-transcribe','languages':['en','hi']},'turn_detection':{'type':'server_vad'}},'output':{'voice':'marin'}}}}
    try:
        r=requests.post('https://api.openai.com/v1/realtime/client_secrets',headers={'Authorization':f'Bearer {key}','Content-Type':'application/json'},json=body,timeout=25); r.raise_for_status(); return r.json()
    except Exception as e: raise HTTPException(502,'Realtime session could not be created: '+str(e)[:180])

@app.post('/api/approvals')
def create_approval(a: ApprovalIn):
    if a.action_type not in {'job_application','email_send','calendar_change','purchase','file_change','other'}: raise HTTPException(400,'Unsupported action type.')
    aid=str(uuid.uuid4())
    with db() as c: c.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?)',(aid,a.action_type,json.dumps(a.payload,ensure_ascii=False),'pending',datetime.now(timezone.utc).isoformat(),None))
    return {'approval_id':aid,'status':'pending','note':'This records approval intent only. It does not execute the external action.'}

@app.get('/api/approvals')
def list_approvals():
    with db() as c: rows=c.execute('SELECT id,action_type,payload_json,status,created_at,decided_at FROM approvals ORDER BY created_at DESC LIMIT 50').fetchall()
    return [dict(r) for r in rows]

@app.post('/api/approvals/{approval_id}/decision')
def decide_approval(approval_id: str, d: ApprovalDecision):
    decision=d.decision.lower()
    if decision not in {'approved','rejected'}: raise HTTPException(400,'Decision must be approved or rejected.')
    with db() as c:
        row=c.execute('SELECT id FROM approvals WHERE id=?',(approval_id,)).fetchone()
        if not row: raise HTTPException(404,'Approval request not found.')
        c.execute('UPDATE approvals SET status=?,decided_at=? WHERE id=?',(decision,datetime.now(timezone.utc).isoformat(),approval_id))
    return {'approval_id':approval_id,'status':decision,'executed':False,'note':'Approval is recorded. A separate connected action executor is required to perform it.'}


@app.post('/api/meeting/transcribe')
async def transcribe_meeting(file: UploadFile = File(...)):
    key=os.getenv('OPENAI_API_KEY')
    if not key: raise HTTPException(503,'Meeting transcription requires OPENAI_API_KEY.')
    raw=await _read_upload_limited(file, 25*1024*1024)
    try:
        files={'file':(file.filename or 'meeting.webm',raw,file.content_type or 'audio/webm')}
        data={'model':os.getenv('OPENAI_TRANSCRIPTION_MODEL','gpt-4o-mini-transcribe'),'response_format':'json'}
        r=requests.post('https://api.openai.com/v1/audio/transcriptions',headers={'Authorization':f'Bearer {key}'},files=files,data=data,timeout=120)
        r.raise_for_status(); return {'transcript':r.json().get('text',''),'filename':file.filename,'notice':'Only the microphone recording explicitly started by the user was processed.'}
    except Exception as e: raise HTTPException(502,'Transcription failed: '+str(e)[:180])


# ===== ASTRION_ADVANCED_CAREER_V1 =====
from pydantic import BaseModel as _AstrionBaseModel
class _AstrionAutoSearchIn(_AstrionBaseModel):
    query: str = ''
    location: str = ''
    max_results: int = 20
class _AstrionTailorIn(_AstrionBaseModel):
    job_id: str = ''
    job_title: str = ''
    company: str = ''
    description: str = ''
class _AstrionApplyPrepIn(_AstrionBaseModel):
    job_id: str = ''
    job_title: str = ''
    company: str = ''
    job_url: str = ''
    description: str = ''

with db() as _c:
    _c.execute("CREATE TABLE IF NOT EXISTS career_automation (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER DEFAULT 0, query TEXT DEFAULT '', location TEXT DEFAULT '', frequency TEXT DEFAULT 'daily', last_run TEXT)")
    _c.execute("CREATE TABLE IF NOT EXISTS career_packets (id TEXT PRIMARY KEY, job_id TEXT, company TEXT, role TEXT, job_url TEXT, tailored_cv TEXT, cover_letter TEXT, answers TEXT, match_score INTEGER, status TEXT, created_at TEXT)")

@app.get('/api/career/automation')
def astrion_career_automation_get():
    with db() as c:
        r=c.execute('SELECT * FROM career_automation WHERE id=1').fetchone()
    return dict(r) if r else {'id':1,'enabled':0,'query':'','location':'','frequency':'daily','last_run':None}

@app.post('/api/career/automation/run')
def astrion_career_automation_run():
    cfg=astrion_career_automation_get()
    if not cfg.get('enabled'): return {'ran':False,'note':'Career automation is paused.'}
    return astrion_career_auto_search(_AstrionAutoSearchIn(query=cfg.get('query') or '',location=cfg.get('location') or '',max_results=25))

@app.post('/api/career/automation')
def astrion_career_automation_save(payload: dict):
    q=str(payload.get('query') or '').strip()
    loc=str(payload.get('location') or '').strip()
    freq=str(payload.get('frequency') or 'daily').lower()
    if freq not in ('daily','twice_daily','weekly'): freq='daily'
    enabled=1 if payload.get('enabled') else 0
    with db() as c:
        c.execute("INSERT INTO career_automation(id,enabled,query,location,frequency) VALUES(1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled,query=excluded.query,location=excluded.location,frequency=excluded.frequency",(enabled,q,loc,freq))
    return {'saved':True,'enabled':bool(enabled),'frequency':freq,'note':'Schedule settings saved. Run INSTALL_CAREER_SCHEDULE.bat once to schedule a daily 9:00 AM search in Windows Task Scheduler.'}

def _astrion_career_score(job, profile):
    text=' '.join(str(job.get(k) or '') for k in ('title','description','location')).lower()
    roles=[x.strip().lower() for x in re.split(r'[,;\n]',str(profile.get('target_roles') or '')) if x.strip()]
    exp=str(profile.get('experience') or '').lower()
    score=25
    for role in roles:
        words=[w for w in re.findall(r'[a-z0-9]+',role) if len(w)>2]
        if words:
            score += min(25, sum(1 for w in words if w in text)*5)
    for word in ('manager','operations','technical','it','hospital','facility','service delivery','coordination'):
        if word in text: score += 3
    if 'remote' in text: score += 5
    if any(x in exp for x in ('10','11','12','13','14','15')): score += 4
    return max(0,min(100,score))

@app.post('/api/career/auto-search')
def astrion_career_auto_search(p: _AstrionAutoSearchIn):
    profile=get_profile() or {}
    query=(p.query or profile.get('target_roles') or 'IT Operations Manager').strip()
    location=(p.location or profile.get('location') or 'India').strip()
    if not query: raise HTTPException(400,'Set target roles in Candidate Profile first.')
    jobs=[]; errors=[]
    key=os.getenv('TAVILY_API_KEY')
    if key:
        try:
            payload={'api_key':key,'query':f'active current job vacancies {query} in {location} apply careers official employer site','search_depth':'advanced','max_results':max(5,min(30,p.max_results)),'include_answer':False}
            rr=requests.post('https://api.tavily.com/search',json=payload,timeout=35); rr.raise_for_status()
            for x in rr.json().get('results',[]):
                url=str(x.get('url') or '')
                if not url.startswith('http'): continue
                jobs.append({'id':'web_'+str(abs(hash(url))),'title':x.get('title') or 'Job opening - verify details','company':'See employer listing','location':location,'salary':'Not stated','url':url,'source':'Web discovery','description':str(x.get('content') or '')[:5000]})
        except Exception as e: errors.append('Web discovery: '+str(e)[:180])
    # Existing ATS search remains available and uses company board slugs configured in the Career Engine.
    seen=set(); clean=[]
    for j in jobs:
        u=j.get('url','')
        if u and u not in seen:
            seen.add(u); j['match_score']=_astrion_career_score(j,profile); clean.append(j)
    clean.sort(key=lambda x:x['match_score'],reverse=True)
    with db() as c:
        for j in clean:
            c.execute("INSERT OR IGNORE INTO jobs(id,title,company,location,salary,url,source,description,match_score,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,'Discovered',?)",(str(uuid.uuid4()),j['title'],j['company'],j['location'],j['salary'],j['url'],j['source'],j['description'],j['match_score'],datetime.now(timezone.utc).isoformat()))
        c.execute("INSERT INTO career_automation(id,enabled,query,location,frequency,last_run) VALUES(1,0,?,?, 'daily', ?) ON CONFLICT(id) DO UPDATE SET last_run=excluded.last_run",(query,location,datetime.now(timezone.utc).isoformat()))
    return {'count':len(clean),'jobs':clean,'errors':errors,'query':query,'location':location,'note':'Results are discovery leads, not guaranteed active vacancies. Verify vacancy status and employer domain before applying. Search requires TAVILY_API_KEY for broad web discovery.'}

@app.post('/api/career/tailor-advanced')
def astrion_career_tailor_advanced(p: _AstrionTailorIn):
    profile=get_profile() or {}; cv=str(profile.get('resume_text') or '')
    if not cv.strip(): raise HTTPException(400,'Upload and save your base CV in My Profile first.')
    if not p.description.strip(): raise HTTPException(400,'Paste the complete job description or select a discovered vacancy.')
    prompt=f"""You are ASTRION's senior ATS resume strategist. Create a truthful, role-specific application package. Never invent employers, dates, education, metrics, tools, achievements or certifications. Use only facts in the candidate CV. If evidence is missing, mark [CANDIDATE TO CONFIRM]. Return clear sections: 1) MATCH SCORE 0-100 with reasons, 2) ATS KEYWORD GAP, 3) TAILORED CV in clean plain text preserving real chronology and facts, 4) COVER LETTER, 5) APPLICATION FORM ANSWERS for summary, relevant experience, strengths, notice period and salary (use placeholders if unknown), 6) INTERVIEW QUESTIONS AND ANSWER GUIDANCE, 7) FINAL FACT-CHECK LIST.\nROLE: {p.job_title}\nCOMPANY: {p.company}\nCANDIDATE PROFILE: {json.dumps({k:profile.get(k,'') for k in ('name','experience','target_roles','salary','location')})}\nBASE CV:\n{cv[:18000]}\nJOB DESCRIPTION:\n{p.description[:12000]}"""
    result=llm(prompt)
    if not result: raise HTTPException(503,'AI provider is not configured. Check the current Gemini setup; no CV or application was sent.')
    return {'package':result,'requires_review':True,'submitted':False}

@app.post('/api/career/auto-apply/prepare')
def astrion_career_apply_prepare(p: _AstrionApplyPrepIn):
    profile=get_profile() or {}
    if not profile.get('resume_text'): raise HTTPException(400,'Save your base CV first.')
    if not p.description.strip(): raise HTTPException(400,'Job description is required to prepare a safe application.')
    result=astrion_career_tailor_advanced(_AstrionTailorIn(job_id=p.job_id,job_title=p.job_title,company=p.company,description=p.description))
    packet_id=str(uuid.uuid4())
    with db() as c:
        c.execute("INSERT INTO career_packets(id,job_id,company,role,job_url,tailored_cv,cover_letter,answers,match_score,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(packet_id,p.job_id,p.company,p.job_title,p.job_url,result['package'],'','',0,'Needs review',datetime.now(timezone.utc).isoformat()))
    return {'packet_id':packet_id,'application_package':result['package'],'status':'Needs review','submitted':False,'next_step':'Review the package, open the official employer link, and submit yourself. ASTRION does not bypass employer security or submit without your approval.'}

@app.get('/api/career/packets')
def astrion_career_packets():
    with db() as c: rows=c.execute('SELECT id,job_id,company,role,job_url,status,created_at FROM career_packets ORDER BY created_at DESC LIMIT 50').fetchall()
    return [dict(x) for x in rows]

@app.post('/api/career/packets/{packet_id}/status')
def astrion_career_packet_status(packet_id: str, payload: dict):
    status=str(payload.get('status') or 'Needs review')
    if status not in ('Needs review','Ready to submit','Applied','Interview','Rejected','Withdrawn'): raise HTTPException(400,'Invalid application status.')
    with db() as c:
        cur=c.execute('UPDATE career_packets SET status=? WHERE id=?',(status,packet_id))
        if cur.rowcount==0: raise HTTPException(404,'Application packet not found.')
    return {'updated':True,'status':status}
# ===== END ASTRION_ADVANCED_CAREER_V1 =====


# ===== ASTRION_JOB_AUTOPILOT_V2 =====
# Adds role-aware multi-source discovery, explainable scoring, JD extraction,
# AI-tailored application packs, queue tracking and scheduled search hooks.
import hashlib as _astrion_hashlib
from html.parser import HTMLParser as _AstrionHTMLParser
from urllib.parse import urlparse as _astrion_urlparse

class _AstrionJobSearchV2(BaseModel):
    query: str = ''
    location: str = ''
    board_slugs: list[str] = []
    max_results: int = 30

class _AstrionJobPrepareV2(BaseModel):
    job_id: str = ''
    title: str = ''
    company: str = ''
    location: str = ''
    url: str = ''
    description: str = ''

class _AstrionJobStatusV2(BaseModel):
    status: str
    note: str = ''

with db() as _ajc:
    _ajc.execute("CREATE TABLE IF NOT EXISTS astrion_job_config_v2 (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER DEFAULT 0, query TEXT DEFAULT '', location TEXT DEFAULT 'India / Remote', board_slugs TEXT DEFAULT '', frequency TEXT DEFAULT 'daily', updated_at TEXT)")
    _ajc.execute("CREATE TABLE IF NOT EXISTS astrion_job_packets_v2 (id TEXT PRIMARY KEY, job_id TEXT, title TEXT, company TEXT, location TEXT, job_url TEXT, match_score INTEGER, match_reasons TEXT, tailored_cv TEXT, cover_letter TEXT, application_answers TEXT, interview_prep TEXT, status TEXT DEFAULT 'Needs review', created_at TEXT, updated_at TEXT)")
    _ajc.execute("CREATE TABLE IF NOT EXISTS astrion_job_runs_v2 (id TEXT PRIMARY KEY, query TEXT, location TEXT, found INTEGER, created_at TEXT, summary TEXT)")

class _AstrionTextExtractorV2(_AstrionHTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','noscript','svg'): self.skip += 1
        if tag in ('p','br','li','div','h1','h2','h3'): self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script','style','noscript','svg') and self.skip: self.skip -= 1
        if tag in ('p','li','div','h1','h2','h3'): self.parts.append('\n')
    def handle_data(self, data):
        if not self.skip and data.strip(): self.parts.append(data.strip())

def _astrion_fetch_jd_v2(url):
    if not url: return ''
    parsed=_astrion_urlparse(url)
    if parsed.scheme not in ('http','https') or not parsed.hostname: return ''
    host=parsed.hostname.lower()
    if host in ('localhost','127.0.0.1','0.0.0.0','::1') or host.endswith('.local'): return ''
    try:
        resp=requests.get(url,headers={'User-Agent':'Mozilla/5.0 (compatible; ASTRIONJobResearch/2.0)'},timeout=18,allow_redirects=True)
        final=_astrion_urlparse(resp.url)
        if final.scheme not in ('http','https') or final.hostname in ('localhost','127.0.0.1','0.0.0.0','::1'): return ''
        resp.raise_for_status()
        parser=_AstrionTextExtractorV2(); parser.feed(resp.text[:1500000])
        return re.sub(r'\n{3,}','\n\n',' '.join(parser.parts))[:18000]
    except Exception: return ''

def _astrion_profile_roles_v2(profile):
    raw=str(profile.get('target_roles') or '')
    roles=[x.strip() for x in re.split(r'[,;\n|]+',raw) if x.strip()]
    return roles[:12] or ['IT Operations Manager','Technical Manager','Hospital Operations Manager','Facility Manager','Service Delivery Manager']

def _astrion_score_job_v2(job, profile):
    title=str(job.get('title') or '').lower(); desc=str(job.get('description') or '').lower(); loc=str(job.get('location') or '').lower()
    full=title+' '+desc[:9000]+' '+loc
    roles=_astrion_profile_roles_v2(profile)
    role_terms=set()
    for role in roles: role_terms.update(w for w in re.findall(r'[a-z0-9+#.]+',role.lower()) if len(w)>2)
    title_hits=sum(1 for w in role_terms if w in title)
    all_hits=sum(1 for w in role_terms if w in full)
    base=20 + min(35,title_hits*9) + min(20,max(0,all_hits-title_hits)*2)
    candidate_exp=str(profile.get('experience') or '')
    exp_match=re.search(r'(\d{1,2})\s*\+?\s*years?',candidate_exp.lower())
    if exp_match:
        exp=int(exp_match.group(1))
        if any(f'{n} year' in full or f'{n}+ year' in full for n in range(1,min(exp,20)+1)): base+=5
    desired=str(profile.get('location') or 'India').lower()
    if 'remote' in full: base+=8
    elif any(x in loc for x in ('india','kolkata','asansol','west bengal')): base+=5
    elif desired and any(w in loc for w in desired.split() if len(w)>3): base+=4
    skill_terms=('operations','vendor management','service delivery','incident','mis','asset','coordination','facility','hospital','broadcast','transmission','it support','stakeholder','team management','excel')
    base+=min(12,sum(1 for x in skill_terms if x in full and x in str(profile.get('resume_text') or '').lower())*2)
    score=max(0,min(100,base))
    reasons=[]
    if title_hits: reasons.append(f'{title_hits} target-role terms appear in job title')
    if all_hits>title_hits: reasons.append(f'{all_hits-title_hits} additional role terms appear in JD')
    if 'remote' in full: reasons.append('Remote wording found')
    if not reasons: reasons.append('Low direct keyword overlap; inspect JD manually')
    return score,reasons

def _astrion_extract_json_v2(text):
    if isinstance(text,dict): return text
    raw=str(text or '').strip()
    raw=re.sub(r'^```(?:json)?\s*|\s*```$','',raw,flags=re.I)
    try: return json.loads(raw)
    except Exception:
        m=re.search(r'\{.*\}',raw,re.S)
        if m:
            try: return json.loads(m.group(0))
            except Exception: pass
    return None

@app.get('/api/career/v2/config')
def astrion_job_config_get_v2():
    with db() as c: r=c.execute('SELECT * FROM astrion_job_config_v2 WHERE id=1').fetchone()
    if not r: return {'enabled':0,'query':','.join(_astrion_profile_roles_v2(get_profile() or {})),'location':'India / Remote','board_slugs':'','frequency':'daily'}
    return dict(r)

@app.post('/api/career/v2/config')
def astrion_job_config_save_v2(payload: dict):
    enabled=1 if payload.get('enabled') else 0
    query=str(payload.get('query') or '').strip()[:500]
    location=str(payload.get('location') or 'India / Remote').strip()[:200]
    slugs=','.join(dict.fromkeys(x.strip().lower() for x in re.split(r'[,;\s]+',str(payload.get('board_slugs') or '')) if re.fullmatch(r'[a-z0-9][a-z0-9_-]{1,80}',x.strip().lower())))[:3000]
    freq=str(payload.get('frequency') or 'daily').lower()
    if freq not in ('daily','twice_daily','weekly'): freq='daily'
    with db() as c:
        c.execute("INSERT INTO astrion_job_config_v2(id,enabled,query,location,board_slugs,frequency,updated_at) VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled,query=excluded.query,location=excluded.location,board_slugs=excluded.board_slugs,frequency=excluded.frequency,updated_at=excluded.updated_at",(enabled,query,location,slugs,freq,datetime.now(timezone.utc).isoformat()))
    return {'saved':True,'enabled':bool(enabled),'frequency':freq,'board_slugs':slugs,'note':'Saved. Install the Windows scheduled task once; ASTRION must be running and the PC awake for scheduled searches.'}

@app.post('/api/career/v2/search')
def astrion_job_search_v2(p: _AstrionJobSearchV2):
    profile=get_profile() or {}
    query=(p.query or ', '.join(_astrion_profile_roles_v2(profile))).strip()
    location=(p.location or profile.get('location') or 'India / Remote').strip()
    roles=[x.strip() for x in re.split(r'[,;\n]+',query) if x.strip()][:8]
    if not roles: raise HTTPException(400,'Set target roles in Candidate Profile.')
    slugs=p.board_slugs[:30]
    cfg=astrion_job_config_get_v2()
    if not slugs: slugs=[x.strip() for x in str(cfg.get('board_slugs') or '').split(',') if x.strip()]
    jobs=[]; errors=[]; limit=max(5,min(50,p.max_results))
    # Direct public company ATS feeds (no API key needed; company board slugs required).
    for slug in slugs:
        for src in ('greenhouse','lever','ashby'):
            try:
                if src=='greenhouse':
                    data=requests.get(f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true',timeout=14).json()
                    rows=data.get('jobs',[])
                    for j in rows:
                        desc=re.sub(r'<[^>]+>',' ',j.get('content') or '')
                        jobs.append({'title':j.get('title',''),'company':slug,'location':(j.get('location') or {}).get('name',''),'salary':'','url':j.get('absolute_url',''),'source':'Greenhouse','description':desc[:14000]})
                elif src=='lever':
                    rows=requests.get(f'https://api.lever.co/v0/postings/{slug}?mode=json',timeout=14).json()
                    for j in rows if isinstance(rows,list) else []:
                        cat=j.get('categories') or {}; jobs.append({'title':j.get('text',''),'company':slug,'location':cat.get('location',''),'salary':'','url':j.get('hostedUrl',''),'source':'Lever','description':j.get('descriptionPlain','')[:14000]})
                else:
                    data=requests.get(f'https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true',timeout=14).json()
                    for j in data.get('jobs',[]):
                        comp=j.get('compensation') or {}; jobs.append({'title':j.get('title',''),'company':slug,'location':j.get('location',''),'salary':comp.get('summary',''),'url':j.get('jobUrl',''),'source':'Ashby','description':j.get('descriptionPlain','')[:14000]})
            except Exception as e: errors.append(f'{src}/{slug}: {str(e)[:120]}')
    # Broad discovery; results are leads and must be verified on employer site.
    tavily=os.getenv('TAVILY_API_KEY')
    if tavily:
        for role in roles[:5]:
            try:
                rr=requests.post('https://api.tavily.com/search',json={'api_key':tavily,'query':f'{role} jobs hiring {location} official company careers apply current vacancy','search_depth':'advanced','max_results':min(10,limit),'include_answer':False},timeout=28); rr.raise_for_status()
                for x in rr.json().get('results',[]):
                    u=str(x.get('url') or '')
                    if u.startswith('http'):
                        jobs.append({'title':x.get('title') or 'Job listing — verify title','company':'See employer listing','location':location,'salary':'Not stated','url':u,'source':'Tavily web discovery','description':str(x.get('content') or '')[:5000]})
            except Exception as e: errors.append('Web search: '+str(e)[:130])
    seen=set(); clean=[]
    for j in jobs:
        url=j.get('url','').strip()
        if not url or url in seen: continue
        seen.add(url)
        score,reasons=_astrion_score_job_v2(j,profile)
        j['id']=_astrion_hashlib.sha256(url.encode()).hexdigest()[:20]; j['match_score']=score; j['match_reasons']=reasons
        clean.append(j)
    clean.sort(key=lambda x:(x['match_score'],bool(x.get('description'))),reverse=True)
    clean=clean[:limit]
    with db() as c:
        for j in clean:
            c.execute("INSERT OR IGNORE INTO jobs(id,title,company,location,salary,url,source,description,match_score,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,'Discovered',?)",(j['id'],j['title'],j['company'],j['location'],j['salary'],j['url'],j['source'],j['description'],j['match_score'],datetime.now(timezone.utc).isoformat()))
        c.execute('INSERT INTO astrion_job_runs_v2(id,query,location,found,created_at,summary) VALUES(?,?,?,?,?,?)',(str(uuid.uuid4()),query,location,len(clean),datetime.now(timezone.utc).isoformat(),'; '.join(errors[:5])))
    return {'count':len(clean),'jobs':clean,'errors':errors,'roles_searched':roles,'location':location,'sources':['Greenhouse','Lever','Ashby']+(['Tavily'] if tavily else []),'note':'Match score is a screening estimate, not a hiring probability. Search leads are not guaranteed active; verify dates, salary, eligibility and employer domain.'}

@app.post('/api/career/v2/prepare')
def astrion_job_prepare_v2(p: _AstrionJobPrepareV2):
    profile=get_profile() or {}; resume=str(profile.get('resume_text') or '').strip()
    if not resume: raise HTTPException(400,'Upload and save your base CV in My Profile first.')
    jd=(p.description or '').strip()
    if len(jd)<300 and p.url:
        jd=_astrion_fetch_jd_v2(p.url)
    if len(jd)<120: raise HTTPException(400,'Full job description could not be extracted. Paste the complete JD manually for accurate tailoring.')
    prompt=f"""You are ASTRION's expert ATS resume and application strategist. Work only from evidence in the candidate's base CV. Never invent employers, dates, job titles, qualifications, certifications, tools, achievements, salary, metrics, or responsibilities. Never upgrade a title or claim a skill without evidence. Tailor phrasing and ordering to the exact JD while preserving truthful chronology. Output valid JSON only with keys: match_score (integer 0-100), match_reasons (array), missing_requirements (array), tailored_cv (complete ATS-friendly plain text CV), cover_letter (specific concise letter), application_answers (object with professional_summary, relevant_experience, strengths, notice_period, expected_salary; use 'Candidate to confirm' where unknown), interview_prep (array of likely questions and truthful answer guidance), fact_check (array of items candidate must verify). Keep contact details only if present in CV/profile. Do not include markdown fences.
CANDIDATE PROFILE: {json.dumps({k:profile.get(k,'') for k in ('name','email','phone','location','experience','target_roles','salary')},ensure_ascii=False)}
BASE CV:
{resume[:20000]}
JOB TITLE: {p.title}
COMPANY: {p.company}
LOCATION: {p.location}
JOB DESCRIPTION:
{jd[:16000]}"""
    raw=llm(prompt)
    if not raw: raise HTTPException(503,'AI provider is not configured. Check the Gemini connection. No application has been submitted.')
    data=_astrion_extract_json_v2(raw)
    if not data or not data.get('tailored_cv'):
        data={'match_score':0,'match_reasons':['AI returned a non-structured response; review the raw output below.'],'missing_requirements':[],'tailored_cv':str(raw),'cover_letter':'','application_answers':{},'interview_prep':[],'fact_check':['Review all facts before using this draft.'],'raw_output':str(raw)}
    packet_id=str(uuid.uuid4()); now=datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute('INSERT INTO astrion_job_packets_v2(id,job_id,title,company,location,job_url,match_score,match_reasons,tailored_cv,cover_letter,application_answers,interview_prep,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(packet_id,p.job_id,p.title,p.company,p.location,p.url,int(data.get('match_score') or 0),json.dumps(data.get('match_reasons') or [],ensure_ascii=False),str(data.get('tailored_cv') or ''),str(data.get('cover_letter') or ''),json.dumps(data.get('application_answers') or {},ensure_ascii=False),json.dumps(data.get('interview_prep') or [],ensure_ascii=False),'Needs review',now,now))
    return {'packet_id':packet_id,'package':data,'status':'Needs review','submitted':False,'message':'CV, cover letter, form answers and interview prep saved. Nothing has been sent to the employer.'}

@app.get('/api/career/v2/packets')
def astrion_job_packets_v2():
    with db() as c: rows=c.execute('SELECT id,job_id,title,company,location,job_url,match_score,status,created_at FROM astrion_job_packets_v2 ORDER BY created_at DESC LIMIT 100').fetchall()
    return [dict(r) for r in rows]

@app.get('/api/career/v2/packets/{packet_id}')
def astrion_job_packet_get_v2(packet_id: str):
    with db() as c: row=c.execute('SELECT * FROM astrion_job_packets_v2 WHERE id=?',(packet_id,)).fetchone()
    if not row: raise HTTPException(404,'Application packet not found.')
    d=dict(row)
    for key in ('match_reasons','application_answers','interview_prep'):
        try: d[key]=json.loads(d.get(key) or '[]')
        except Exception: pass
    return d

@app.post('/api/career/v2/packets/{packet_id}/status')
def astrion_job_packet_status_v2(packet_id: str, p: _AstrionJobStatusV2):
    allowed=('Needs review','Ready to submit','Applied','Interview','Rejected','Withdrawn')
    if p.status not in allowed: raise HTTPException(400,'Invalid status.')
    with db() as c:
        cur=c.execute('UPDATE astrion_job_packets_v2 SET status=?,updated_at=? WHERE id=?',(p.status,datetime.now(timezone.utc).isoformat(),packet_id))
        if not cur.rowcount: raise HTTPException(404,'Application packet not found.')
    return {'updated':True,'status':p.status,'note':'Status updated locally. This does not submit an external application.'}

@app.post('/api/career/v2/automation/run')
def astrion_job_automation_run_v2():
    cfg=astrion_job_config_get_v2()
    if not cfg.get('enabled'): return {'ran':False,'note':'Automation is paused in Career Autopilot settings.'}
    return astrion_job_search_v2(_AstrionJobSearchV2(query=cfg.get('query') or '',location=cfg.get('location') or 'India / Remote',max_results=40))
# ===== END ASTRION_JOB_AUTOPILOT_V2 =====
