// Screenshot the Scenario A recommendation card for the paper's Figure 2.
// Usage: node scripts/paper_figure2.mjs <frontend-url> <project-id> <out-dir>
import { chromium } from "@playwright/test";

const [base = "http://localhost:5174", projectId, out = "."] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
await page.goto(`${base}/login`);
await page.getByLabel("E-mail").fill("ananya@example.edu");
await page.getByLabel("Password").fill("scenario-a-password");
await page.getByRole("button", { name: "Sign in" }).click();
await page.waitForURL(/dashboard|profile/);
await page.goto(`${base}/projects/${projectId}/recommendations`);
await page.addStyleTag({ content: "header { position: static !important; }" });
const cards = page.locator("article");
await cards.first().waitFor({ timeout: 60_000 });

// Figure 2: the top card (expected: Candidate Y) with its explanation expanded.
const top = cards.first();
await top.getByRole("button", { name: "Why this rank?" }).click();
await top.screenshot({ path: `${out}/figure2_recommendation_card.png` });

// Supporting image: the ranked list for comparison with Candidate X.
const x = cards.filter({ hasText: "Candidate X" });
await x.screenshot({ path: `${out}/figure2b_candidate_x_card.png` });
const names = await cards.locator("h3 a").allTextContents();
console.log("ranking:", names.join(" > "));
await browser.close();
