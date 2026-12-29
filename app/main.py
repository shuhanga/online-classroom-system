import os, csv, io, json, uuid, shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import create_engine, String, Integer, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker, Session
from passlib.context import CryptContext
from jinja2 import Environment, FileSystemLoader, select_autoescape
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("CLASSROOM_DATA", str(ROOT.parent / "data")))
UPLOADS = DATA / "uploads"
DATA.mkdir(parents=True, exist_ok=True)
UPLOADS.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA / 'classroom.db'}")
SECRET_KEY = os.getenv("SECRET_KEY", "CHANGE-THIS-SECRET-KEY-BEFORE-DEPLOYMENT")
TEACHER_USERNAME = os.getenv("TEACHER_USERNAME", "teacher")
TEACHER_PASSWORD = os.getenv("TEACHER_PASSWORD", "ChangeMe123!")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "12"))

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
app = FastAPI(title="在线课堂答题与作业系统")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="lax", https_only=os.getenv("COOKIE_SECURE", "0") == "1")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
templates = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html"]))

class Base(DeclarativeBase): pass

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="student")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Course(Base):
    __tablename__ = "courses"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    invite_code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    join_open: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Enrollment(Base):
    __tablename__ = "enrollments"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Quiz(Base):
    __tablename__ = "quizzes"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    image_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    qtype: Mapped[str] = mapped_column(String(20))
    options_json: Mapped[str] = mapped_column(Text, default="[]")
    answer_json: Mapped[str] = mapped_column(Text, default="[]")
    points: Mapped[int] = mapped_column(Integer, default=1)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=60)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    show_result: Mapped[bool] = mapped_column(Boolean, default=True)
    starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class QuizSubmission(Base):
    __tablename__ = "quiz_submissions"
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("quizzes.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    answer_json: Mapped[str] = mapped_column(Text, default="[]")
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    teacher_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    teacher_comment: Mapped[str] = mapped_column(Text, default="")

class Assignment(Base):
    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"))
    title: Mapped[str] = mapped_column(String(200))
    instructions: Mapped[str] = mapped_column(Text, default="")
    image_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    deadline: Mapped[datetime] = mapped_column(DateTime)
    allow_late: Mapped[bool] = mapped_column(Boolean, default=False)
    points: Mapped[int] = mapped_column(Integer, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class AssignmentSubmission(Base):
    __tablename__ = "assignment_submissions"
    id: Mapped[int] = mapped_column(primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    answer_text: Mapped[str] = mapped_column(Text, default="")
    files_json: Mapped[str] = mapped_column(Text, default="[]")
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    late: Mapped[bool] = mapped_column(Boolean, default=False)

Base.metadata.create_all(engine)

def db():
    s = SessionLocal()
    try: yield s
    finally: s.close()

def seed():
    with SessionLocal() as s:
        if not s.query(User).filter_by(role="teacher").first():
            s.add(User(username=TEACHER_USERNAME, display_name="主教师", password_hash=pwd.hash(TEACHER_PASSWORD), role="teacher"))
            s.commit()
seed()

def current_user(request: Request, s: Session):
    uid = request.session.get("uid")
    return s.get(User, uid) if uid else None

def page(request, name, **ctx):
    user = ctx.pop("user", None)
    template = templates.get_template(name)
    return HTMLResponse(template.render(request=request, user=user, **ctx))

def require_teacher(request: Request, s: Session):
    u = current_user(request, s)
    if not u or u.role != "teacher": raise HTTPException(403, "需要教师权限")
    return u

def require_login(request: Request, s: Session):
    u = current_user(request, s)
    if not u or not u.active: raise HTTPException(401, "请先登录")
    return u

def enrolled(s, user, course_id):
    return s.query(Enrollment).filter_by(user_id=user.id, course_id=course_id).first() is not None

def safe_upload(upload: UploadFile, allowed=None):
    if not upload or not upload.filename: return None
    ext = Path(upload.filename).suffix.lower()
    allowed = allowed or {".jpg",".jpeg",".png",".webp",".gif",".pdf"}
    if ext not in allowed: raise HTTPException(400, "不支持的文件格式")
    data = upload.file.read()
    if len(data) > MAX_UPLOAD_MB * 1024 * 1024: raise HTTPException(413, f"文件不能超过 {MAX_UPLOAD_MB}MB")
    name = f"{uuid.uuid4().hex}{ext}"
    (UPLOADS / name).write_bytes(data)
    return f"/uploads/{name}"

app.mount("/uploads", StaticFiles(directory=UPLOADS), name="uploads")

async def broadcast(course_id: int, message: dict):
    stale=[]
    for ws in connections.get(course_id, set()):
        try: await ws.send_json(message)
        except: stale.append(ws)
    for ws in stale: connections[course_id].discard(ws)
connections = {}

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    with SessionLocal() as s:
        u=current_user(request,s)
        if not u: return RedirectResponse("/login",303)
        if u.role=="teacher": return RedirectResponse("/teacher",303)
        return RedirectResponse("/student",303)

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return page(request,"login.html",user=None,error=None)

@app.post("/login")
def login(request: Request, username: str=Form(...), password: str=Form(...)):
    with SessionLocal() as s:
        u=s.query(User).filter_by(username=username.strip()).first()
        if not u or not u.active or not pwd.verify(password,u.password_hash):
            return page(request,"login.html",user=None,error="用户名或密码错误")
        request.session["uid"]=u.id
        return RedirectResponse("/teacher" if u.role=="teacher" else "/student",303)

@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login",303)

@app.get("/teacher", response_class=HTMLResponse)
def teacher_home(request: Request):
    with SessionLocal() as s:
        u=require_teacher(request,s)
        courses=s.query(Course).order_by(Course.created_at.desc()).all()
        students=s.query(User).filter_by(role="student").order_by(User.username).all()
        return page(request,"teacher.html",user=u,courses=courses,students=students)

@app.post("/teacher/course")
def create_course(request: Request,title: str=Form(...),description: str=Form("")):
    with SessionLocal() as s:
        require_teacher(request,s)
        c=Course(title=title.strip(),description=description,invite_code=uuid.uuid4().hex[:12])
        s.add(c); s.commit()
        return RedirectResponse("/teacher",303)

@app.post("/teacher/course/{course_id}/toggle")
def toggle_course(request: Request,course_id:int):
    with SessionLocal() as s:
        require_teacher(request,s); c=s.get(Course,course_id)
        if not c: raise HTTPException(404)
        c.join_open=not c.join_open; s.commit()
        return RedirectResponse("/teacher",303)

@app.post("/teacher/students/import")
async def import_students(request: Request, file: UploadFile=File(...)):
    with SessionLocal() as s:
        require_teacher(request,s)
        content=await file.read()
        rows=[]
        ext=Path(file.filename).suffix.lower()
        if ext==".xlsx":
            wb=load_workbook(io.BytesIO(content),read_only=True,data_only=True)
            ws=wb.active
            rows=list(ws.iter_rows(values_only=True))
        elif ext==".csv":
            rows=list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        else: raise HTTPException(400,"请上传 CSV 或 XLSX 文件")
        created=0; skipped=0
        for i,row in enumerate(rows):
            if not row or len(row)<2: continue
            username=str(row[0] or "").strip()
            display=str(row[1] or username).strip()
            password=str(row[2] or "123456").strip() if len(row)>2 else "123456"
            if i==0 and username.lower() in ("学号","账号","username","student_id"): continue
            if not username: continue
            if s.query(User).filter_by(username=username).first(): skipped+=1; continue
            s.add(User(username=username,display_name=display,password_hash=pwd.hash(password),role="student"))
            created+=1
        s.commit()
        return RedirectResponse(f"/teacher?notice=导入成功：{created}人，跳过：{skipped}人",303)

@app.post("/teacher/student/{user_id}/reset")
def reset_student(request:Request,user_id:int,password:str=Form("123456")):
    with SessionLocal() as s:
        require_teacher(request,s); u=s.get(User,user_id)
        if not u or u.role!="student": raise HTTPException(404)
        u.password_hash=pwd.hash(password); s.commit()
        return RedirectResponse("/teacher",303)

@app.post("/teacher/course/{course_id}/enroll")
def enroll_all(request:Request,course_id:int):
    with SessionLocal() as s:
        require_teacher(request,s)
        c=s.get(Course,course_id)
        if not c: raise HTTPException(404)
        for u in s.query(User).filter_by(role="student",active=True).all():
            if not enrolled(s,u,course_id): s.add(Enrollment(user_id=u.id,course_id=course_id))
        s.commit()
        return RedirectResponse(f"/teacher/course/{course_id}",303)

@app.get("/teacher/course/{course_id}",response_class=HTMLResponse)
def course_detail(request:Request,course_id:int):
    with SessionLocal() as s:
        u=require_teacher(request,s); c=s.get(Course,course_id)
        if not c: raise HTTPException(404)
        quizzes=s.query(Quiz).filter_by(course_id=course_id).order_by(Quiz.created_at.desc()).all()
        assignments=s.query(Assignment).filter_by(course_id=course_id).order_by(Assignment.created_at.desc()).all()
        members=s.query(Enrollment).filter_by(course_id=course_id).all()
        return page(request,"course.html",user=u,course=c,quizzes=quizzes,assignments=assignments,members=members)

@app.post("/teacher/course/{course_id}/quiz")
async def create_quiz(request:Request,course_id:int,title:str=Form(...),body:str=Form(""),qtype:str=Form(...),
 options:str=Form(""),answers:str=Form(""),points:int=Form(1),duration:int=Form(60),image:UploadFile=File(None)):
    with SessionLocal() as s:
        require_teacher(request,s); c=s.get(Course,course_id)
        if not c: raise HTTPException(404)
        if qtype not in ("single","multiple","fill"): raise HTTPException(400)
        opts=[x.strip() for x in options.splitlines() if x.strip()]
        ans=[x.strip() for x in answers.split("|") if x.strip()]
        if qtype=="single" and len(ans)>1: raise HTTPException(400,"单选题只能设置一个标准答案")
        p=safe_upload(image) if image else None
        q=Quiz(course_id=course_id,title=title,body=body,qtype=qtype,options_json=json.dumps(opts,ensure_ascii=False),
               answer_json=json.dumps(ans,ensure_ascii=False),points=max(0,points),duration_seconds=max(5,min(duration,86400)),
               image_path=p,status="draft")
        s.add(q); s.commit()
        return RedirectResponse(f"/teacher/course/{course_id}",303)

@app.post("/teacher/quiz/{quiz_id}/start")
async def start_quiz(request:Request,quiz_id:int):
    with SessionLocal() as s:
        require_teacher(request,s); q=s.get(Quiz,quiz_id)
        if not q: raise HTTPException(404)
        q.status="active"; q.starts_at=datetime.utcnow(); q.ends_at=q.starts_at+timedelta(seconds=q.duration_seconds)
        s.commit(); cid=q.course_id
    await broadcast(cid,{"type":"quiz_started","quiz_id":quiz_id})
    return RedirectResponse(f"/teacher/course/{cid}",303)

@app.post("/teacher/quiz/{quiz_id}/close")
async def close_quiz(request:Request,quiz_id:int):
    with SessionLocal() as s:
        require_teacher(request,s); q=s.get(Quiz,quiz_id)
        if not q: raise HTTPException(404)
        q.status="closed"; s.commit(); cid=q.course_id
    await broadcast(cid,{"type":"quiz_closed","quiz_id":quiz_id})
    return RedirectResponse(f"/teacher/course/{cid}",303)

@app.post("/teacher/quiz/{quiz_id}/publish-result")
def publish_result(request:Request,quiz_id:int):
    with SessionLocal() as s:
        require_teacher(request,s); q=s.get(Quiz,quiz_id)
        if not q: raise HTTPException(404)
        q.show_result=True; s.commit()
        return RedirectResponse(f"/teacher/course/{q.course_id}",303)

@app.get("/teacher/quiz/{quiz_id}/results",response_class=HTMLResponse)
def quiz_results(request:Request,quiz_id:int):
    with SessionLocal() as s:
        u=require_teacher(request,s); q=s.get(Quiz,quiz_id)
        if not q: raise HTTPException(404)
        subs=s.query(QuizSubmission).filter_by(quiz_id=quiz_id).all()
        data=[{"student":s.get(User,x.user_id),"submission":x} for x in subs]
        return page(request,"results.html",user=u,quiz=q,items=data)

@app.post("/teacher/submission/{sub_id}/score")
def score_submission(request:Request,sub_id:int,score:int=Form(...),comment:str=Form("")):
    with SessionLocal() as s:
        require_teacher(request,s); sub=s.get(QuizSubmission,sub_id)
        if not sub: raise HTTPException(404)
        q=s.get(Quiz,sub.quiz_id); sub.teacher_score=max(0,min(score,q.points)); sub.teacher_comment=comment
        s.commit()
        return RedirectResponse(f"/teacher/quiz/{q.id}/results",303)

@app.post("/teacher/course/{course_id}/assignment")
async def create_assignment(request:Request,course_id:int,title:str=Form(...),instructions:str=Form(""),
 deadline:str=Form(...),points:int=Form(100),late_policy:str=Form("teacher"),image:UploadFile=File(None)):
    with SessionLocal() as s:
        require_teacher(request,s)
        try: due=datetime.fromisoformat(deadline)
        except: raise HTTPException(400,"截止时间格式错误")
        p=safe_upload(image) if image else None
        a=Assignment(course_id=course_id,title=title,instructions=instructions,deadline=due,points=max(0,points),
                     allow_late=(late_policy=="allow"),image_path=p)
        s.add(a); s.commit()
        return RedirectResponse(f"/teacher/course/{course_id}",303)

@app.get("/teacher/assignment/{assignment_id}",response_class=HTMLResponse)
def assignment_results(request:Request,assignment_id:int):
    with SessionLocal() as s:
        u=require_teacher(request,s); a=s.get(Assignment,assignment_id)
        if not a: raise HTTPException(404)
        subs=s.query(AssignmentSubmission).filter_by(assignment_id=assignment_id).all()
        items=[{"student":s.get(User,x.user_id),"submission":x} for x in subs]
        return page(request,"assignment_results.html",user=u,assignment=a,items=items)

@app.post("/teacher/assignment/{assignment_id}/policy")
def assignment_policy(request:Request,assignment_id:int,allow_late:str=Form(...)):
    with SessionLocal() as s:
        require_teacher(request,s); a=s.get(Assignment,assignment_id)
        if not a: raise HTTPException(404)
        a.allow_late=(allow_late=="yes"); s.commit()
        return RedirectResponse(f"/teacher/assignment/{assignment_id}",303)

@app.post("/teacher/assignment-submission/{sub_id}/grade")
def grade_assignment(request:Request,sub_id:int,score:int=Form(...),comment:str=Form("")):
    with SessionLocal() as s:
        require_teacher(request,s); sub=s.get(AssignmentSubmission,sub_id)
        if not sub: raise HTTPException(404)
        a=s.get(Assignment,sub.assignment_id); sub.score=max(0,min(score,a.points)); sub.comment=comment
        s.commit()
        return RedirectResponse(f"/teacher/assignment/{a.id}",303)

@app.get("/student",response_class=HTMLResponse)
def student_home(request:Request):
    with SessionLocal() as s:
        u=require_login(request,s)
        if u.role=="teacher": return RedirectResponse("/teacher",303)
        enrolls=s.query(Enrollment).filter_by(user_id=u.id).all()
        courses=[s.get(Course,e.course_id) for e in enrolls]
        return page(request,"student.html",user=u,courses=courses)

@app.get("/join/{code}")
def join_course(request:Request,code:str):
    with SessionLocal() as s:
        u=require_login(request,s)
        c=s.query(Course).filter_by(invite_code=code).first()
        if not c or not c.join_open: raise HTTPException(404,"邀请链接无效或已关闭")
        if not enrolled(s,u,c.id): s.add(Enrollment(user_id=u.id,course_id=c.id)); s.commit()
        return RedirectResponse(f"/student/course/{c.id}",303)

@app.get("/student/course/{course_id}",response_class=HTMLResponse)
def student_course(request:Request,course_id:int):
    with SessionLocal() as s:
        u=require_login(request,s)
        if not enrolled(s,u,course_id): raise HTTPException(403)
        c=s.get(Course,course_id)
        quizzes=s.query(Quiz).filter_by(course_id=course_id).order_by(Quiz.created_at.desc()).all()
        assignments=s.query(Assignment).filter_by(course_id=course_id).order_by(Assignment.deadline).all()
        return page(request,"student_course.html",user=u,course=c,quizzes=quizzes,assignments=assignments)

@app.get("/student/quiz/{quiz_id}",response_class=HTMLResponse)
def take_quiz(request:Request,quiz_id:int):
    with SessionLocal() as s:
        u=require_login(request,s); q=s.get(Quiz,quiz_id)
        if not q or not enrolled(s,u,q.course_id): raise HTTPException(404)
        sub=s.query(QuizSubmission).filter_by(quiz_id=q.id,user_id=u.id).first()
        if sub: return RedirectResponse(f"/student/quiz/{quiz_id}/result",303)
        if q.status != "active": raise HTTPException(403, "教师尚未发布或答题已经结束")
        if q.ends_at and datetime.utcnow() >= q.ends_at:
            sub=QuizSubmission(quiz_id=q.id,user_id=u.id,answer_json="[]",score=0)
            s.add(sub); s.commit()
            return RedirectResponse(f"/student/quiz/{quiz_id}/result",303)
        return page(request,"take_quiz.html",user=u,quiz=q,options=json.loads(q.options_json))

@app.post("/student/quiz/{quiz_id}/submit")
async def submit_quiz(request:Request,quiz_id:int):
    form=await request.form()
    with SessionLocal() as s:
        u=require_login(request,s); q=s.get(Quiz,quiz_id)
        if not q or not enrolled(s,u,q.course_id): raise HTTPException(404)
        if q.status!="active": raise HTTPException(403,"教师已结束本题")
        if s.query(QuizSubmission).filter_by(quiz_id=q.id,user_id=u.id).first(): raise HTTPException(409,"已经提交")
        expired = bool(q.ends_at and datetime.utcnow() >= q.ends_at)
        if q.qtype=="multiple": ans=form.getlist("answer")
        else: ans=[str(form.get("answer","")).strip()]
        if expired:
            ans=[]
            score=0
        else:
            correct=json.loads(q.answer_json)
            score=q.points if (sorted([x.casefold() for x in ans])==sorted([x.casefold() for x in correct])) else 0
        sub=QuizSubmission(quiz_id=q.id,user_id=u.id,answer_json=json.dumps(ans,ensure_ascii=False),score=score)
        s.add(sub); s.commit()
        return RedirectResponse(f"/student/quiz/{quiz_id}/result",303)

@app.get("/student/quiz/{quiz_id}/result",response_class=HTMLResponse)
def quiz_result(request:Request,quiz_id:int):
    with SessionLocal() as s:
        u=require_login(request,s); q=s.get(Quiz,quiz_id)
        if not q or not enrolled(s,u,q.course_id): raise HTTPException(404)
        sub=s.query(QuizSubmission).filter_by(quiz_id=q.id,user_id=u.id).first()
        if not sub: raise HTTPException(404,"尚未提交")
        return page(request,"quiz_result.html",user=u,quiz=q,submission=sub,show=q.show_result or q.status=="closed",
                    correct=json.loads(q.answer_json),answer=json.loads(sub.answer_json))

@app.get("/student/assignment/{assignment_id}",response_class=HTMLResponse)
def assignment_page(request:Request,assignment_id:int):
    with SessionLocal() as s:
        u=require_login(request,s); a=s.get(Assignment,assignment_id)
        if not a or not enrolled(s,u,a.course_id): raise HTTPException(404)
        sub=s.query(AssignmentSubmission).filter_by(assignment_id=a.id,user_id=u.id).first()
        return page(request,"assignment.html",user=u,assignment=a,submission=sub)

@app.post("/student/assignment/{assignment_id}/submit")
async def submit_assignment(request:Request,assignment_id:int,text_answer:str=Form(""),files:list[UploadFile]=File([])):
    with SessionLocal() as s:
        u=require_login(request,s); a=s.get(Assignment,assignment_id)
        if not a or not enrolled(s,u,a.course_id): raise HTTPException(404)
        late=datetime.utcnow()>a.deadline
        if late and not a.allow_late: raise HTTPException(403,"已超过截止时间，教师尚未开放补交")
        existing=s.query(AssignmentSubmission).filter_by(assignment_id=a.id,user_id=u.id).first()
        saved=[]
        for f in files:
            p=safe_upload(f)
            if p: saved.append(p)
        if existing:
            existing.answer_text=text_answer; existing.files_json=json.dumps(saved,ensure_ascii=False); existing.submitted_at=datetime.utcnow(); existing.late=late
        else:
            s.add(AssignmentSubmission(assignment_id=a.id,user_id=u.id,answer_text=text_answer,files_json=json.dumps(saved,ensure_ascii=False),late=late))
        s.commit()
        return RedirectResponse(f"/student/assignment/{a.id}",303)

@app.websocket("/ws/course/{course_id}")
async def course_ws(websocket:WebSocket,course_id:int):
    await websocket.accept()
    connections.setdefault(course_id,set()).add(websocket)
    try:
        while True: await websocket.receive_text()
    except WebSocketDisconnect:
        connections.get(course_id,set()).discard(websocket)

@app.get("/health")
def health(): return {"status":"ok"}

templates.filters["loads"] = json.loads
