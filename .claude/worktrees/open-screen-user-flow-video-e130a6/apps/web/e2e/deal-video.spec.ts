import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

const origin = "http://localhost:5173";
const viewport = { width: 1440, height: 900 };

async function login(page: Page, email: string, password: string) {
  await page.goto(origin + "/login");
  await page.getByLabel("Work email").fill(email);
  await page.locator('input[type=password]').fill(password);
  await page.getByRole("button", { name: "Sign in to workspace" }).click();
  await expect(page).not.toHaveURL(/\/login$/);
}

for (const custom of [false, true]) {
  test(custom ? "Modified investor offer" : "Publish to shared contract", async ({ browser }, info) => {
    const fixture = JSON.parse(execFileSync("docker", ["--context", "desktop-linux", "exec", "-i",
      "crowdraise-core-1", "python", "manage.py", "shell", "-c", "import sys; exec(sys.stdin.read())"],
      { input: readFileSync(new URL("./seed.py", import.meta.url)), encoding: "utf8" }).trim().split("\n").pop()!);
    const ctx = await Promise.all(["founder", "investor"].map(role => browser.newContext({
      viewport, recordVideo: { dir: info.outputPath(role), size: viewport }
    })));
    const [f, i] = await Promise.all(ctx.map(c => c.newPage()));
    const errors: string[] = [];
    for (const p of [f, i]) p.on("pageerror", e => errors.push(e.message));
    const shot = (page: Page, name: string) => page.screenshot({ path: info.outputPath(name + ".png") });
    const btn = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
    let failed = false;
    try {
      await Promise.all([login(f, fixture.founder, fixture.password), login(i, fixture.investor, fixture.password)]);
      await Promise.all(ctx.map(c => c.tracing.start({ screenshots: true, snapshots: true })));
      for (const page of [f,i]) {
        page.on("response", r => {
          const path = new URL(r.url()).pathname;
          if (path.startsWith("/api/v1/") && r.status() >= 400) errors.push(r.status()+" "+path);
        });
        page.on("requestfailed", req => {
          if (req.url().includes("/api/v1/") && req.failure()?.errorText !== "net::ERR_ABORTED")
            errors.push(req.method()+" "+new URL(req.url()).pathname+" "+req.failure()?.errorText);
        });
      }
      await f.goto(origin + "/startups/new");
      await f.getByLabel("Startup name").fill(fixture.name);
      await f.getByLabel("Tagline").fill("Working capital for clean energy installers");
      await f.getByLabel("Industry").selectOption("fintech");
      await f.getByLabel("Stage").selectOption("mvp");
      await shot(f, "00-create");
      await btn(f, "Create startup and start pitch").click();
      await expect(f).toHaveURL(/\/startups\/[\w-]+\/pitch/);
      const startup = new URL(f.url()).pathname.split("/")[2];
      execFileSync("docker", ["--context", "desktop-linux", "exec", "-i", "-e", "DEMO_STARTUP=" + startup,
        "-e", "DEMO_FOUNDER=" + fixture.founder, "crowdraise-core-1", "python", "manage.py", "shell",
        "-c", "import sys; exec(sys.stdin.read())"], { input: readFileSync(new URL("./prepare_pitch.py", import.meta.url)) });
      await f.goto(origin + "/startups/" + startup + "/documents");
      await btn(f, "Publish startup").scrollIntoViewIfNeeded();
      await shot(f, "01-publish");
      await btn(f, "Publish startup").click();
      await expect(f.getByText("Your startup is live")).toBeVisible();
      await i.goto(origin + "/discover?q=" + encodeURIComponent(fixture.name));
      const card = i.getByRole("article").filter({ hasText: fixture.name });
      await expect(card).toContainText("$50,000.00");
      await expect(card).toContainText("10.00%");
      await shot(i, "02-discovery");
      await card.getByRole("link", { name: /View startup/ }).click();
      await btn(i, "Send Offer").click();
      const dialog = i.getByRole("dialog");
      for (const [amount, equity] of [["25000", "5%"], ["50000", "10%"], ["500", "0.1%"]]) {
        await dialog.getByRole("spinbutton", { name: /Investment amount/ }).fill(amount);
        await expect(dialog.getByTestId("auto-calculated-equity")).toContainText(equity);
      }
      if (custom) {
        await dialog.getByLabel("Customize equity").check();
        await dialog.getByPlaceholder("0.1", { exact: true }).fill("0.125");
      }
      await shot(i, "03-offer");
      await dialog.getByRole("button", { name: "Send Offer", exact: true }).click();
      await i.getByRole("link", { name: /Open deal room/ }).click();
      await expect(i).toHaveURL(/\/deals\/[\w-]+/);
      const dealPath = new URL(i.url()).pathname;
      await f.goto(i.url());
      const terms = custom ? "$500.00 for 0.125% equity" : "$500.00 for 0.1% equity";
      await expect(f.getByText(terms, { exact: true })).toBeVisible();
      await btn(f, "Accept offer").scrollIntoViewIfNeeded();
      await shot(f, "04-review");
      await btn(f, "Accept offer").click();
      await expect(btn(f, "Confirm & Finalize Deal")).toBeVisible();
      if (custom) {
        await i.goto(origin + "/pitch/" + startup);
        await btn(i, "Send Offer").click();
        await expect(i.getByRole("dialog")).toContainText("10.00%");
        expect(errors).toEqual([]);
        return;
      }
      for (const [from, to, message] of [[i,f,"Can you include quarterly revenue reports?"],[f,i,"Yes, quarterly revenue reports are included."]] as const) {
        await from.getByPlaceholder(/^Message /).fill(message);
        await btn(from, "Send").click();
        await to.reload();
        await expect(to.getByText(message, { exact: true }).first()).toBeVisible();
      }
      await i.getByPlaceholder(/^Message /).scrollIntoViewIfNeeded();
      await shot(i, "05-chat");
      await btn(i, "Confirm & Finalize Deal").click();
      await expect(i.getByText("✓ Investor confirmed", { exact: true })).toBeVisible();
      await f.reload();
      await btn(f, "Confirm & Finalize Deal").click();
      await f.getByRole("link", { name: /Open Contract Draft/ }).click();
      await expect(f).toHaveURL(/\/contracts\/[\w-]+/);
      await i.goto(f.url());
      for (const page of [f,i]) {
        await page.reload();
        await expect(page.getByText(/Between Ada Lane .*Eli Reed/)).toBeVisible();
        await expect(page.locator("#terms")).toContainText("500");
      }
      await shot(i, "06-contract");
      const generate = btn(f, "Generate contract draft");
      if (await generate.isVisible()) await generate.click();
      await expect(btn(f, "Edit clauses")).toBeVisible({ timeout: 45000 });
      await i.reload();
      await expect(btn(i, "Edit clauses")).toBeVisible();
      await expect(i.locator("#draft-clauses")).toContainText("quarterly revenue reports", { ignoreCase: true });
      await shot(i, "07-draft");
      await btn(f, "Edit clauses").click();
      await btn(f, "Add clause").click();
      await f.getByLabel(/^Clause \d+ title$/).last().fill("Reporting schedule");
      await f.getByLabel(/^Clause \d+ body$/).last().fill("Deliver quarterly reports within thirty days.");
      await btn(f, "Save Draft v2").click();
      await expect(f.getByRole("heading", {name:"Reporting schedule"})).toBeVisible();
      await i.reload();
      await expect(i.getByRole("heading", {name:"Reporting schedule"})).toBeVisible();
      await btn(i, "Edit clauses").click();
      await i.getByRole("button",{name:/^Remove clause /}).last().click();
      await btn(i, "Save Draft v3").click();
      await expect(btn(i, "Edit clauses")).toBeVisible();
      await f.reload();
      await expect(btn(f, "Edit clauses")).toBeVisible();
      await expect(f.getByRole("heading", {name:"Reporting schedule"})).toHaveCount(0);
      for (const [width,height] of [[1440,900],[1366,768],[768,1024],[390,844]]) {
        await i.setViewportSize({width,height});
        await shot(i,"viewport-"+width);
      }
      for (const path of [dealPath+"/offers", dealPath+"/messages", new URL(i.url()).pathname + "/draft"]) {
        const res = await fetch("http://localhost:8000/api/v1" + path);
        expect([401,403]).toContain(res.status);
      }
      expect(errors).toEqual([]);
    } catch (error) {
      failed = true;
      if (errors.length) console.error(errors);
      throw error;
    } finally {
      for (const [idx,p] of [f,i].entries()) {
        await p.screenshot({ path: info.outputPath("last-" + idx + ".png") }).catch(() => {});
        await ctx[idx].tracing.stop(failed ? { path: info.outputPath("trace-" + idx + ".zip") } : {}).catch(() => {});
        await ctx[idx].close();
      }
    }
  });
}
