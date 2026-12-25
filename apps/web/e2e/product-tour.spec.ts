import { test, expect, type Page, type Browser, type Locator } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { readFileSync, mkdirSync, copyFileSync } from "node:fs";

const origin = "http://localhost:5173";
const viewport = { width: 1440, height: 900 };
const OUT = process.env.TOUR_OUT!;
const docker = (env: string[], file: string) => execFileSync("docker", ["--context", "desktop-linux", "exec", "-i",
  ...env.flatMap(e => ["-e", e]), "crowdraise-core-1", "python", "manage.py", "shell", "-c", "import sys; exec(sys.stdin.read())"],
  { input: readFileSync(new URL(file, import.meta.url)), encoding: "utf8" });

const OVERLAY = `(() => {
  const mk = () => {
    if (document.getElementById("__cap") || !document.body) return;
    const d = document.createElement("div"); d.id = "__cap";
    d.style.cssText = "position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:2147483647;max-width:1000px;padding:14px 26px;border-radius:12px;background:rgba(15,39,72,.94);color:#fff;font:600 22px -apple-system,Helvetica,Arial,sans-serif;text-align:center;box-shadow:0 8px 30px rgba(0,0,0,.35);pointer-events:none";
    d.textContent = sessionStorage.getItem("cap") || ""; d.style.display = d.textContent ? "block" : "none";
    document.body.appendChild(d);
  };
  document.addEventListener("DOMContentLoaded", mk); setInterval(mk, 200);
})();
(() => {
  const css = document.createElement("style");
  css.textContent = "@keyframes __rip{from{transform:translate(-50%,-50%) scale(.2);opacity:.9}to{transform:translate(-50%,-50%) scale(2.4);opacity:0}}";
  const init = () => {
    if (document.getElementById("__cur") || !document.body) return;
    document.head.appendChild(css);
    const c = document.createElement("div"); c.id = "__cur";
    c.innerHTML = '<svg width="34" height="34" viewBox="0 0 24 24"><path d="M4 2l16 9-7 2-3 7z" fill="#ff3b30" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    const pos = JSON.parse(sessionStorage.getItem("curpos") || "[80,80]");
    c.style.cssText = "position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;filter:drop-shadow(0 2px 3px rgba(0,0,0,.5));transform:translate(" + pos[0] + "px," + pos[1] + "px)";
    document.body.appendChild(c);
    window.addEventListener("mousemove", e => { c.style.transform = "translate(" + e.clientX + "px," + e.clientY + "px)"; sessionStorage.setItem("curpos", JSON.stringify([e.clientX, e.clientY])); }, true);
    window.addEventListener("mousedown", e => {
      const r = document.createElement("div");
      r.style.cssText = "position:fixed;left:" + e.clientX + "px;top:" + e.clientY + "px;width:60px;height:60px;border-radius:50%;border:4px solid #ff3b30;background:rgba(255,59,48,.25);z-index:2147483646;pointer-events:none;animation:__rip .7s ease-out forwards";
      document.body.appendChild(r); setTimeout(() => r.remove(), 800);
    }, true);
  };
  document.addEventListener("DOMContentLoaded", init); setInterval(init, 200);
})();`;


async function mv(loc: Locator) {
  await loc.scrollIntoViewIfNeeded();
  const b = await loc.boundingBox();
  if (b) { await loc.page().mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 35 }); await loc.page().waitForTimeout(250); }
}

async function cap(page: Page, text: string, hold = 2600) {
  await page.evaluate(t => { sessionStorage.setItem("cap", t); const d = document.getElementById("__cap");
    if (d) { d.textContent = t; d.style.display = t ? "block" : "none"; } }, text);
  await page.waitForTimeout(hold);
}

async function segment(browser: Browser, name: string, fn: (p: Page) => Promise<void>) {
  const ctx = await browser.newContext({ viewport, recordVideo: { dir: `${OUT}/raw-${name}`, size: viewport } });
  await ctx.addInitScript(OVERLAY);
  const page = await ctx.newPage();
  try { await fn(page); await page.waitForTimeout(800); }
  finally { const v = page.video(); await ctx.close(); if (v) copyFileSync(await v.path(), `${OUT}/${name}.webm`); }
}

async function login(page: Page, email: string, password: string) {
  await page.goto(origin + "/login");
  await mv(page.getByLabel("Work email"));
  await page.getByLabel("Work email").fill(email);
  await mv(page.locator("input[type=password]"));
  await page.locator("input[type=password]").fill(password);
  await mv(page.getByRole("button", { name: "Sign in to workspace" }));
  await page.getByRole("button", { name: "Sign in to workspace" }).click();
  await expect(page).not.toHaveURL(/\/login$/);
}

test("CrowdRaise product tour", async ({ browser }) => {
  test.setTimeout(600_000);
  mkdirSync(OUT, { recursive: true });
  const fx = JSON.parse(docker([], "./seed.py").trim().split("\n").pop()!);
  const btn = (p: Page, n: string) => p.getByRole("button", { name: n, exact: true });
  let startup = "", dealUrl = "";

  await segment(browser, "1-founder", async f => {
    await login(f, fx.founder, fx.password);
    await cap(f, "Founders sign in to their workspace");
    await f.goto(origin + "/startups/new");
    await mv(f.getByLabel("Startup name"));
    await f.getByLabel("Startup name").fill(fx.name);
    await mv(f.getByLabel("Tagline"));
    await f.getByLabel("Tagline").fill("Working capital for clean energy installers");
    await mv(f.getByLabel("Industry"));
    await f.getByLabel("Industry").selectOption("fintech");
    await mv(f.getByLabel("Stage"));
    await f.getByLabel("Stage").selectOption("mvp");
    await cap(f, "A founder creates a startup in Pitch Studio");
    await mv(btn(f, "Create startup and start pitch"));
    await btn(f, "Create startup and start pitch").click();
    await expect(f).toHaveURL(/\/startups\/[\w-]+\/pitch/);
    startup = new URL(f.url()).pathname.split("/")[2];
    await cap(f, "The AI-guided pitch builder walks through the story, market and ask", 3500);
    docker(["DEMO_STARTUP=" + startup, "DEMO_FOUNDER=" + fx.founder], "./prepare_pitch.py");
    await f.goto(origin + "/startups/" + startup + "/documents");
    await cap(f, "Feasibility report, deck, proposal and summary are generated", 3500);
    await f.goto(origin + "/startups/" + startup + "/view");
    await cap(f, "A final review page shows the live preview before publishing", 3000);
    await btn(f, "Publish startup").scrollIntoViewIfNeeded();
    await mv(btn(f, "Publish startup"));
    await btn(f, "Publish startup").click();
    await expect(f.getByText("Your startup is live")).toBeVisible();
    await cap(f, "One click publishes the startup to the marketplace", 3000);
  });

  await segment(browser, "2-investor", async i => {
    await login(i, fx.investor, fx.password);
    await cap(i, "Investors sign in and browse the marketplace");
    await i.goto(origin + "/discover?q=" + encodeURIComponent(fx.name));
    const card = i.getByRole("article").filter({ hasText: fx.name });
    await expect(card).toContainText("$50,000.00");
    await cap(i, "The published startup appears in Discover: $50,000 for 10% equity", 3500);
    await mv(card.getByRole("link", { name: /View startup/ }));
    await card.getByRole("link", { name: /View startup/ }).click();
    await cap(i, "The investor reviews the full pitch", 3000);
    await mv(btn(i, "Send Offer"));
    await btn(i, "Send Offer").click();
    const dialog = i.getByRole("dialog");
    for (const [amount, equity] of [["25000", "5%"], ["500", "0.1%"]]) {
      await mv(dialog.getByRole("spinbutton", { name: /Investment amount/ }));
      await dialog.getByRole("spinbutton", { name: /Investment amount/ }).fill(amount);
      await expect(dialog.getByTestId("auto-calculated-equity")).toContainText(equity);
      await cap(i, `Equity is calculated automatically: $${Number(amount).toLocaleString()} buys ${equity}`, 2800);
    }
    await mv(dialog.getByRole("button", { name: "Send Offer", exact: true }));
    await dialog.getByRole("button", { name: "Send Offer", exact: true }).click();
    await mv(i.getByRole("link", { name: /Open deal room/ }));
    await i.getByRole("link", { name: /Open deal room/ }).click();
    await expect(i).toHaveURL(/\/deals\/[\w-]+/);
    dealUrl = i.url();
    await cap(i, "The offer opens a private deal room with the founder", 3000);
  });

  await segment(browser, "3-founder-deal", async f => {
    await login(f, fx.founder, fx.password);
    await f.goto(dealUrl);
    await expect(f.getByText("$500.00 for 0.1% equity", { exact: true })).toBeVisible();
    await cap(f, "The founder receives the offer in real time", 3000);
    await btn(f, "Accept offer").scrollIntoViewIfNeeded();
    await mv(btn(f, "Accept offer"));
    await btn(f, "Accept offer").click();
    await expect(btn(f, "Confirm & Finalize Deal")).toBeVisible();
    await cap(f, "The founder accepts the terms", 3000);
    await mv(f.getByPlaceholder(/^Message /));
    await f.getByPlaceholder(/^Message /).fill("Welcome aboard! Quarterly revenue reports are included.");
    await mv(btn(f, "Send"));
    await btn(f, "Send").click();
    await cap(f, "Both sides negotiate details in the deal chat", 3000);
    await mv(btn(f, "Confirm & Finalize Deal"));
    await btn(f, "Confirm & Finalize Deal").click();
    await cap(f, "The founder confirms the deal", 2500);
  });

  await segment(browser, "4-investor-contract", async i => {
    await login(i, fx.investor, fx.password);
    await i.goto(dealUrl);
    await expect(i.getByText("Welcome aboard! Quarterly revenue reports are included.").first()).toBeVisible();
    await cap(i, "The investor reads the reply and confirms", 3000);
    await mv(btn(i, "Confirm & Finalize Deal"));
    await btn(i, "Confirm & Finalize Deal").click();
    await expect(i.getByRole("link", { name: /Open Contract Draft/ })).toBeVisible();
    await mv(i.getByRole("link", { name: /Open Contract Draft/ }));
    await i.getByRole("link", { name: /Open Contract Draft/ }).click();
    await expect(i).toHaveURL(/\/contracts\/[\w-]+/);
    await cap(i, "Mutual confirmation creates the contract workspace", 3000);
    const generate = btn(i, "Generate contract draft");
    if (await generate.isVisible()) await generate.click();
    await expect(i.locator("#draft-clauses")).toContainText("quarterly revenue reports", { ignoreCase: true, timeout: 60000 });
    await cap(i, "A contract draft is generated from the agreed terms and chat", 4000);
    await i.locator("#terms").scrollIntoViewIfNeeded().catch(() => {});
    await cap(i, "Investment terms are locked in and ready to sign", 3500);
  });
});
