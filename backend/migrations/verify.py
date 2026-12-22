"""Run from repository root. Uses only a new ephemeral MySQL instance."""

import argparse
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pymysql
from sqlalchemy import URL, create_engine

sys.path.insert(0, "backend")
from app.db.models import Base, prepare_models

parser = argparse.ArgumentParser()
parser.add_argument("--mysqld", required=True, type=Path)
parser.add_argument("--temp-dir", required=True, type=Path)
opts = parser.parse_args()
exe = str(opts.mysqld.resolve(strict=True))
with tempfile.TemporaryDirectory(dir=opts.temp_dir.resolve(strict=True)) as temp:
    base = Path(temp).as_posix()
    args = [
        exe,
        "--no-defaults",
        "--datadir=" + base + "/data",
        "--tmpdir=" + base,
        "--secure-file-priv=NULL",
        "--skip-log-bin",
        "--mysqlx=OFF",
        "--innodb-buffer-pool-size=32M",
        "--log-error=" + base + "/mysql.err",
    ]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    pwd = secrets.token_hex(20)
    Path(temp, "init.sql").write_text(
        "ALTER USER 'root'@'localhost' IDENTIFIED BY '" + pwd + "';\n"
    )
    proc = None
    try:
        subprocess.run(args + ["--initialize-insecure"], check=True, cwd=temp)
        proc = subprocess.Popen(
            args
            + [
                "--bind-address=127.0.0.1",
                "--port=" + str(port),
                "--init-file=" + base + "/init.sql",
            ],
            cwd=temp,
        )
        for i in range(80):
            try:
                db = pymysql.connect(
                    host="127.0.0.1",
                    user="root",
                    password=pwd,
                    port=port,
                    autocommit=True,
                )
                break
            except pymysql.Error:
                if proc.poll() != None:
                    raise
                time.sleep(0.15)
        c = db.cursor()
        c.execute("SELECT @@datadir")
        assert Path(c.fetchone()[0]).resolve() == Path(temp, "data").resolve()
        verified = True

        def run(path):
            sql = "\n".join(
                l
                for l in Path(path).read_text("utf8").splitlines()
                if not l.startswith("--")
            )
            for q in sql.split(";"):
                if q.strip():
                    c.execute(q)

        signatures = []
        for name in ["fresh", "upgrade"]:
            c.execute("CREATE DATABASE " + name)
            db.select_db(name)
            if name == "fresh":
                run("docs/contracts/schema.sql")
            else:
                run("backend/migrations/001_v1.sql")
            c.execute(
                "INSERT INTO users(user_id,username,password_hash) VALUES ('u','test','x'),('b','bob','x')"
            )
            c.execute(
                "INSERT INTO knowledge_bases(kb_id,user_id,name) VALUES ('k','u','demo'),('j','b','demo')"
            )
            doc = "INSERT INTO documents(doc_id,user_id,kb_id,filename,storage_key,sha256,size_bytes,source_id,dedup_scope) VALUES "
            c.execute(
                "INSERT INTO documents(doc_id,user_id,kb_id,filename,storage_key,sha256,size_bytes) VALUES ('d','u','k','test','key','h',1)"
            )
            if name == "upgrade":
                run("backend/migrations/002_chat.sql")
                run("backend/migrations/003_message_filters.sql")
            c.execute("SELECT dedup_scope FROM documents WHERE doc_id='d'")
            assert c.fetchone() == ("file",)
            c.execute(
                "SELECT table_name,column_name,column_type,is_nullable FROM information_schema.columns WHERE table_schema=DATABASE() ORDER BY 1,2"
            )
            signatures.append(c.fetchall())
            c.execute(
                "INSERT INTO message_sources(source_id,user_id,kb_id,name,kind) VALUES ('s','u','k','group','group'),('t','u','k','group','group')"
            )
            c.execute(
                doc
                + "('a','u','k','test','aa','h',1,'s','s'),('c','u','k','test','cc','h',1,'t','t')"
            )

            def reject(q):
                try:
                    c.execute(q)
                except pymysql.Error as e:
                    assert e.args[0] in (1062, 1452, 3819), e
                    return
                raise AssertionError(q)

            reject(doc + "('x','u','k','test','ab','h',1,'s','s')")
            reject(doc + "('x','b','j','test','ab','h',1,'s','s')")
            c.execute(
                "INSERT INTO chat_messages(msg_id,user_id,kb_id,source_id,doc_id,seq,sender,sent_at,body) VALUES ('m','u','k','s','a',1,'T',NOW(),'hi')"
            )
            c.execute(
                "INSERT INTO chunks(chunk_id,user_id,kb_id,doc_id,chunk_index,text) VALUES ('z','u','k','c',0,'hello')"
            )
            reject("INSERT INTO chunk_messages VALUES ('u','k','c','z','m',0)")
            reminder = "INSERT INTO reminders(reminder_id,user_id,kb_id,request_id,request_hash,title,due_at,remind_at,evidence_ids) VALUES "
            c.execute(
                reminder + "('r','u','k','p','hash','t',NOW(),NOW(),JSON_ARRAY('m'))"
            )
            reject(
                reminder + "('r2','u','k','p','hash','t',NOW(),NOW(),JSON_ARRAY('m'))"
            )
            reject(
                reminder
                + "('r3','u','k','q','hash','t',NOW(),NOW()+INTERVAL 1 DAY,JSON_ARRAY('m'))"
            )
            print(name, "OK", len(signatures[-1]))
        assert signatures[0] == signatures[1]
        engine = create_engine(
            URL.create(
                "mysql+pymysql",
                username="root",
                password=pwd,
                host="127.0.0.1",
                port=port,
                database=name,
            )
        )
        prepare_models(engine)
        assert len(Base.metadata.tables) == 11
        print("ORM", len(Base.metadata.tables))
        engine.dispose()
    except Exception:
        print(
            "MySQL verification failed. Check executable, temporary directory and SQL version."
        )
        raise
    finally:
        if proc and proc.poll() is None:
            if "verified" in globals():
                try:
                    db.cursor().execute("SHUTDOWN")
                except pymysql.Error:
                    pass
            else:
                proc.terminate()
            proc.wait(timeout=20)
