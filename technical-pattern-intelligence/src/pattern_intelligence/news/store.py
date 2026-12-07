"""Versioned news metadata. First-seen time is immutable per content version."""
from datetime import datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

STORED_LIMIT=5000  # most stories one read returns; a busy week from every feed fits


class NewsStore:
    def __init__(self,path,seed_from=None):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        if not self.path.exists() and seed_from and Path(seed_from).is_file():
            # Snapshot once: an older running app must not overwrite v2 excerpts.
            with sqlite3.connect(Path(seed_from).resolve().as_uri()+'?mode=ro',uri=True) as source:
                with sqlite3.connect(self.path) as target:source.backup(target)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS articles (id TEXT PRIMARY KEY, source_id TEXT NOT NULL, url TEXT NOT NULL, content_hash TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, payload TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS article_scope ON articles(source_id,url,first_seen)')
            db.execute('CREATE TABLE IF NOT EXISTS feed_state (source_id TEXT PRIMARY KEY, payload TEXT NOT NULL)')

    def connect(self):
        db=sqlite3.connect(self.path,timeout=10);db.row_factory=sqlite3.Row
        return db

    def save(self,source,articles,now=None):
        now=now or datetime.now(timezone.utc)
        added=0;future=0
        with self.connect() as db:
            for article in articles:
                published=article.get('published_at_utc')
                if published and datetime.fromisoformat(published)>now+timedelta(minutes=5):
                    future+=1;continue
                content_hash=hashlib.sha256(json.dumps(article,sort_keys=True).encode()).hexdigest()
                latest=db.execute('SELECT id,content_hash FROM articles WHERE source_id=? AND url=? ORDER BY first_seen DESC,rowid DESC LIMIT 1',
                                  (source.id,article['url'])).fetchone()
                if latest and latest['content_hash']==content_hash:
                    db.execute('UPDATE articles SET last_seen=? WHERE id=?',(now.isoformat(),latest['id']))
                    continue
                # A -> B -> A is a third observation, not a rewrite of the first.
                identity=uuid4().hex
                payload={**article,'id':identity,'source_id':source.id,'source_name':source.name,'source_kind':source.kind,
                         'content_sha256':content_hash,'first_seen_at_utc':now.isoformat(),
                         'claim_verification':'not_independently_verified','access_scope':source.access}
                cursor=db.execute('INSERT OR IGNORE INTO articles VALUES (?,?,?,?,?,?,?)',
                    (identity,source.id,article['url'],content_hash,now.isoformat(),now.isoformat(),json.dumps(payload)))
                added+=cursor.rowcount
                db.execute('UPDATE articles SET last_seen=? WHERE id=?',(now.isoformat(),identity))
        return {'new_versions':added,'future_dated_quarantined':future}

    def state(self,source_id):
        with self.connect() as db:row=db.execute('SELECT payload FROM feed_state WHERE source_id=?',(source_id,)).fetchone()
        return json.loads(row['payload']) if row else {}

    def set_state(self,source_id,payload):
        with self.connect() as db:
            db.execute('INSERT INTO feed_state VALUES (?,?) ON CONFLICT(source_id) DO UPDATE SET payload=excluded.payload',
                       (source_id,json.dumps(payload)))

    def articles(self,limit=500,cutoff=None):
        current=cutoff or datetime.now(timezone.utc)
        with self.connect() as db:
            rows=db.execute('SELECT a.payload,a.last_seen FROM articles a WHERE a.first_seen<=? AND a.first_seen>=? AND NOT EXISTS (SELECT 1 FROM articles b WHERE b.source_id=a.source_id AND b.url=a.url AND (b.first_seen>a.first_seen OR (b.first_seen=a.first_seen AND b.rowid>a.rowid)) AND b.first_seen<=?) ORDER BY a.first_seen DESC,a.rowid DESC LIMIT ?',
                (current.isoformat(),(current-timedelta(days=7)).isoformat(),current.isoformat(),min(int(limit),STORED_LIMIT))).fetchall()
        result=[]
        for row in rows:
            article=json.loads(row['payload'])
            if cutoff is None:article['last_seen_at_utc']=row['last_seen']
            if article.get('published_at_utc') and datetime.fromisoformat(article['published_at_utc'])>current:continue
            result.append(article)
        return result
