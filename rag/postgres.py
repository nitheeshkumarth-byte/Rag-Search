"""PostgreSQL persistence for workplace snapshots, schema dictionaries, and pgvector chunks."""

from contextlib import contextmanager
import json
import os
from secrets import token_urlsafe
from threading import local

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb


@contextmanager
def open_store(settings):
    if settings.database_url:
        yield PostgresStore(settings.database_url)
        return

    from embedded_postgres import get_server, initdb

    directory = settings.data_directory
    directory.mkdir(parents=True, exist_ok=True)
    pgdata = directory / "postgres"
    password_file = directory / "postgres.password"
    if not password_file.exists():
        try:
            descriptor = os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "w", encoding="ascii") as stream:
                stream.write(token_urlsafe(32) + "\n")
    if not (pgdata / "PG_VERSION").exists():
        initdb(["--auth=scram-sha-256", "--encoding=UTF8", "--locale=C", "-U", "postgres",
                "--pwfile", str(password_file.resolve())], pgdata=pgdata.resolve())
    with get_server(pgdata) as server:
        dsn = make_conninfo(server.get_uri(), password=password_file.read_text(encoding="ascii").strip())
        yield PostgresStore(dsn)


class PostgresStore:
    def __init__(self, dsn):
        self.dsn = dsn
        self.connections = local()
        with self.transaction(write=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS rag_documents (
                    namespace text NOT NULL,
                    id text NOT NULL,
                    document jsonb NOT NULL,
                    PRIMARY KEY (namespace, id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    namespace text NOT NULL,
                    id text NOT NULL,
                    document text NOT NULL,
                    metadata jsonb NOT NULL,
                    embedding vector(384) NOT NULL,
                    PRIMARY KEY (namespace, id)
                )
            """)
            conn.execute("""
                CREATE OR REPLACE VIEW rag_workplace_records AS
                SELECT snapshot.namespace, collection.key AS collection,
                       record.value->>'id' AS record_id, record.value AS record
                FROM rag_documents AS snapshot
                CROSS JOIN LATERAL jsonb_each(snapshot.document->'collections') AS collection
                CROSS JOIN LATERAL jsonb_array_elements(collection.value) AS record
                WHERE snapshot.id = 'current'
            """)

    @contextmanager
    def transaction(self, *, write=False):
        if current := getattr(self.connections, "current", None):
            yield current
            return
        with psycopg.connect(self.dsn, connect_timeout=5) as conn:
            self.connections.current = conn
            try:
                if write:
                    conn.execute("SELECT pg_advisory_xact_lock(792074311)")
                else:
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                yield conn
            finally:
                del self.connections.current

    def get_collection(self, name):
        return PostgresCollection(self, name, is_vector=name.endswith("-chunks"))


class PostgresCollection:
    def __init__(self, store, namespace, *, is_vector):
        self.store = store
        self.namespace = namespace
        self.is_vector = is_vector
        self.table = sql.Identifier("rag_chunks" if is_vector else "rag_documents")

    def get(self, *, ids=None, include=()):
        documents = "documents" in include
        metadata = self.is_vector and "metadatas" in include
        selected = ["id"] + (["document"] if documents else []) + (["metadata"] if metadata else [])
        columns = sql.SQL(", ").join(map(sql.Identifier, selected))
        criterion = sql.SQL(" AND id = ANY(%s)") if ids is not None else sql.SQL("")
        params = (self.namespace, list(ids)) if ids is not None else (self.namespace,)
        with self.store.transaction() as conn:
            rows = conn.execute(sql.SQL("SELECT {} FROM {} WHERE namespace = %s {} ORDER BY id").format(
                columns, self.table, criterion), params).fetchall()
        result = {"ids": [row[0] for row in rows]}
        if documents:
            result["documents"] = [row[1] if self.is_vector else json.dumps(row[1], ensure_ascii=False, sort_keys=True)
                                   for row in rows]
        if metadata:
            result["metadatas"] = [row[-1] for row in rows]
        return result

    def upsert(self, *, ids, documents, embeddings=None, metadatas=None):
        with self.store.transaction(write=True) as conn, conn.cursor() as cursor:
            if self.is_vector:
                cursor.executemany("""
                    INSERT INTO rag_chunks (namespace, id, document, metadata, embedding)
                    VALUES (%s, %s, %s, %s, %s::vector)
                    ON CONFLICT (namespace, id) DO UPDATE SET document = excluded.document,
                        metadata = excluded.metadata, embedding = excluded.embedding
                """, [(self.namespace, key, document, Jsonb(metadata), vector_literal(embedding))
                      for key, document, metadata, embedding in zip(ids, documents, metadatas, embeddings, strict=True)])
            else:
                cursor.executemany("""
                    INSERT INTO rag_documents (namespace, id, document) VALUES (%s, %s, %s)
                    ON CONFLICT (namespace, id) DO UPDATE SET document = excluded.document
                """, [(self.namespace, key, Jsonb(json.loads(document))) for key, document in zip(ids, documents, strict=True)])

    def delete(self, *, ids):
        with self.store.transaction(write=True) as conn:
            conn.execute(sql.SQL("DELETE FROM {} WHERE namespace = %s AND id = ANY(%s)").format(self.table),
                         (self.namespace, list(ids)))

    def query(self, *, ids, query_embeddings, n_results, include):
        embedding, = query_embeddings
        with self.store.transaction() as conn:
            rows = conn.execute("""
                SELECT id, embedding <=> %s::vector AS distance FROM rag_chunks
                WHERE namespace = %s AND id = ANY(%s)
                ORDER BY distance, id LIMIT %s
            """, (vector_literal(embedding), self.namespace, list(ids), n_results)).fetchall()
        return {"ids": [[row[0] for row in rows]], "distances": [[row[1] for row in rows]]}


def vector_literal(embedding):
    return json.dumps([float(value) for value in embedding], allow_nan=False)
