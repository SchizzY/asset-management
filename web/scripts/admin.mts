// Grants or revokes the admin role. The only way to change it: the website can't.
//   pnpm admin:grant <email>     pnpm admin:revoke <email>     pnpm admin:list
// In Docker (see the README):
//   docker compose run --rm --no-deps web node scripts/admin.mts grant <email>
// Needs AUTH_DATABASE_URL (the asset_management_auth login), as for auth:migrate.
import { Pool } from "pg";

const USAGE = "Usage: admin.mts grant <email> | revoke <email> | list";
const [command, rawEmail] = process.argv.slice(2);
const email = rawEmail?.trim().toLowerCase(); // Better Auth stores emails in lower case

if (!process.env.AUTH_DATABASE_URL) fail("AUTH_DATABASE_URL must be set (the asset_management_auth login).");
const db = new Pool({ connectionString: process.env.AUTH_DATABASE_URL, options: "-c search_path=auth", max: 1 });

try {
  if (command === "list") {
    const { rows } = await db.query(
      `SELECT u.email FROM admins a JOIN "user" u ON u.id = a.user_id ORDER BY a.granted_at`,
    );
    console.log(rows.length ? rows.map((r) => r.email).join("\n") : "No admins yet.");
  } else if ((command === "grant" || command === "revoke") && email) {
    const { rows } = await db.query(`SELECT id, "createdAt" FROM "user" WHERE email = $1`, [email]);
    if (rows.length === 0) fail(`No account with the email ${email}. Sign up on the website first.`);
    if (command === "grant") {
      await db.query("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", [rows[0].id]);
      // Emails aren't verified, so anyone could have signed up with this one first.
      const created = new Date(rows[0].createdAt).toISOString().slice(0, 16).replace("T", " ");
      console.log(`${email} is now an admin.`);
      console.log(`That account was created ${created} UTC. If that wasn't you, revoke it now.`);
    } else {
      const { rowCount } = await db.query("DELETE FROM admins WHERE user_id = $1", [rows[0].id]);
      console.log(rowCount ? `${email} is no longer an admin.` : `${email} wasn't an admin.`);
    }
  } else {
    fail(USAGE);
  }
} catch (e) {
  // 42P01: no such table. Never print the error itself: it can hold the connection string.
  if ((e as { code?: string }).code === "42P01") fail("The admins table is missing: run auth:migrate first.");
  fail(`Database error (${(e as { code?: string }).code ?? (e as Error).name}).`);
} finally {
  await db.end();
}

function fail(message: string): never {
  console.error(message);
  process.exit(1);
}
