#!/usr/bin/env node
/**
 * Ensures a Pleje API key exists in PostgreSQL and
 * matches /data/secrets/discovery_api_key. The Supervisor hands it to the
 * integration when Home Assistant discovers this app.
 *
 * Hashing and format mirror app/src/lib/server/api_schluessel.ts in Pleje:
 *   key    = "pleje_" + randomBytes(24).toString("base64url")
 *   hash   = sha256(key).digest("hex")
 *   anfang = key.slice(0, 10)
 *
 * If the stored key is missing, malformed, or revoked in Pleje, a new one takes
 * its place with read access. An existing key retains its chosen permissions.
 */
import { createHash, randomBytes } from 'node:crypto';
import { chmodSync, existsSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const KEY_FILE = process.env.PLEJE_DISCOVERY_KEY_FILE || '/data/secrets/discovery_api_key';
const KEY_PATTERN = /^pleje_[A-Za-z0-9_-]{32}$/;
const KEY_NAME = 'Home Assistant (App)';
const MODULES = process.env.PLEJE_NODE_MODULES || '/app/node_modules';

if (!process.env.DATABASE_URL) {
	console.error('pleje-ensure-api-key: DATABASE_URL is not set.');
	process.exit(1);
}

const pkg = JSON.parse(readFileSync(join(MODULES, 'postgres/package.json'), 'utf8'));
const entry =
	typeof pkg.exports === 'string'
		? pkg.exports
		: (pkg.exports?.['.']?.import ?? pkg.exports?.['.']?.default ?? pkg.module ?? pkg.main ?? 'src/index.js');
const { default: postgres } = await import(pathToFileURL(join(MODULES, 'postgres', entry)).href);

const sha256 = (value) => createHash('sha256').update(value).digest('hex');
const sql = postgres(process.env.DATABASE_URL, { max: 1, onnotice: () => {} });

try {
	const stored = existsSync(KEY_FILE) ? readFileSync(KEY_FILE, 'utf8').trim() : '';
	if (KEY_PATTERN.test(stored)) {
		const [row] = await sql`SELECT bereich FROM api_schluessel WHERE hash = ${sha256(stored)}`;
		if (row?.bereich === 'lesen' || row?.bereich === 'haushalt') {
			console.log(`Discovery API key is active (prefix: ${stored.slice(0, 10)}...).`);
			process.exit(0);
		}
		console.log('Stored discovery API key was revoked in Pleje; creating a new one.');
	}

	const key = `pleje_${randomBytes(24).toString('base64url')}`;
	await sql.begin(async (tx) => {
		await tx`DELETE FROM api_schluessel WHERE name = ${KEY_NAME} AND angelegt_von IS NULL`;
		await tx`
			INSERT INTO api_schluessel (name, hash, anfang, bereich)
			VALUES (${KEY_NAME}, ${sha256(key)}, ${key.slice(0, 10)}, 'lesen')
		`;
	});

	const tmp = `${KEY_FILE}.tmp.${process.pid}`;
	writeFileSync(tmp, `${key}\n`, { mode: 0o600 });
	chmodSync(tmp, 0o600);
	renameSync(tmp, KEY_FILE);
	console.log(`Created discovery API key (prefix: ${key.slice(0, 10)}..., scope: lesen).`);
} finally {
	await sql.end();
}
