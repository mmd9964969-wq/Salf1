import test from "node:test";
import assert from "node:assert/strict";
import { databasePoolConfig } from "../lib/database-ssl.js";

test("Altare sslmode=require keeps TLS without certificate verification", () => {
  const config = databasePoolConfig(
    "postgresql://user:pass@db.go.altare.global:5432/salf1?sslmode=require",
    {}
  );
  assert.deepEqual(config.ssl, { rejectUnauthorized: false });
  assert.equal(new URL(config.connectionString).searchParams.has("sslmode"), false);
});

test("non-Altare sslmode=require stays strict", () => {
  const url = "postgresql://user:pass@db.example.com:5432/salf1?sslmode=require";
  assert.deepEqual(databasePoolConfig(url, {}), { connectionString: url });
});

test("verify-full stays strict even on Altare", () => {
  const url = "postgresql://user:pass@db.go.altare.global:5432/salf1?sslmode=verify-full";
  assert.deepEqual(databasePoolConfig(url, {}), { connectionString: url });
});

test("uselibpqcompat require and explicit no-verify are honored", () => {
  for (const url of [
    "postgresql://user:pass@db.example.com/salf1?uselibpqcompat=true&sslmode=require",
    "postgresql://user:pass@db.example.com/salf1?sslmode=no-verify"
  ]) {
    const config = databasePoolConfig(url, {});
    assert.deepEqual(config.ssl, { rejectUnauthorized: false });
    assert.equal(new URL(config.connectionString).searchParams.has("sslmode"), false);
  }
});
