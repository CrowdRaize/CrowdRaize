import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";

test("Founder registration, role and onboarding profile", async ({ page }, info) => {
  const email = "signup." + randomUUID() + "@example.test";
  const password = randomUUID() + "Ax!";
  await page.goto("http://localhost:5173/register");
  await page.getByLabel("Full legal name").fill("Ada Lane");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Create CrowdRaise account" }).click();
  await expect(page).toHaveURL(/verify-email/);
  // Issue a fresh verification token only for this newly registered synthetic account.
  const code = [
    "import os", "from datetime import timedelta", "from crowdraise.accounts.models import User",
    "from crowdraise.auth.tokens import issue_email_token",
    "user=User.objects.get(email=os.environ['DEMO_EMAIL'], status='pending_email')",
    "print(issue_email_token(user,'verify_email',timedelta(minutes=5)))"
  ].join("\n");
  const token = execFileSync("docker", ["--context","desktop-linux","exec","-e","DEMO_EMAIL="+email,
    "crowdraise-core-1","python","manage.py","shell","-c",code], {encoding:"utf8"}).trim().split("\n").pop()!;
  await page.goto("http://localhost:5173/verify-email?token="+encodeURIComponent(token));
  await page.getByRole("link", { name: "Continue to sign in" }).click();
  await page.getByLabel("Work email").fill(email);
  await page.locator('input[type=password]').fill(password);
  await page.getByRole("button",{name:"Sign in to workspace"}).click();
  await expect(page.getByRole("radio",{name:/Founder/})).toBeChecked();
  await page.screenshot({path:info.outputPath("signup-role.png")});
  await page.getByRole("button",{name:"Continue as Founder"}).click();
  await page.getByLabel("Country").selectOption("US");
  await page.getByLabel("State",{exact:true}).selectOption("DE");
  await page.getByLabel("Date of birth").fill("1990-04-17");
  await page.getByRole("button",{name:"Save and continue"}).click();
  await page.getByLabel("Headline").fill("Clean energy finance");
  await page.getByLabel("About you").fill("I build treasury tools that help independent solar installers manage working capital.");
  await page.getByLabel("Skills").fill("Treasury, Product");
  await page.getByRole("button",{name:"Save and continue"}).click();
  await page.getByRole("radio", { name:"No, this is my first" }).check();
  await page.getByRole("button",{name:"Save and continue"}).click();
  await expect(page.getByRole("heading",{name:"Verify your identity"})).toBeVisible();
});
