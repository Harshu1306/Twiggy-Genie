import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  CITY_CENTROIDS,
  parseAllergenInput,
  parseDislikedFoods,
  resolveClientLocationForCity,
} from "./preferences.ts";

test("parseAllergenInput maps aliases like milk and prawns and flags unmatched terms", () => {
  const res = parseAllergenInput(["peanut"], "milk, prawns, sesame, mustard");
  assert.deepEqual(res.matched, ["dairy", "peanut", "shellfish"]);
  assert.deepEqual(res.unmatched, ["sesame", "mustard"]);
  assert.deepEqual(res.mappedFromText, [
    { input: "milk", mappedTo: "dairy" },
    { input: "prawns", mappedTo: "shellfish" },
  ]);

  // Persisted unsupported allergens from profile.allergens remain flagged in unmatched
  const persisted = parseAllergenInput(["peanut", "sesame"], "");
  assert.deepEqual(persisted.matched, ["peanut"]);
  assert.deepEqual(persisted.unmatched, ["sesame"]);
});

test("parseDislikedFoods normalizes and deduplicates comma-separated terms", () => {
  assert.deepEqual(
    parseDislikedFoods("Mushroom, Paneer; mushroom,  "),
    ["mushroom", "paneer"]
  );
});

test("resolveClientLocationForCity keeps in-city coords and falls back when far or denied", () => {
  const near = resolveClientLocationForCity("Bengaluru", 12.9716, 77.5946);
  assert.equal(near.fellBack, false);
  assert.equal(near.lat, 12.9716);

  // Mumbai coords while Bengaluru is selected -> falls back to Bengaluru centroid
  const far = resolveClientLocationForCity("Bengaluru", 19.076, 72.8777);
  assert.equal(far.fellBack, true);
  assert.deepEqual([far.lat, far.lng], CITY_CENTROIDS.Bengaluru);

  // Denied permission (null coords) -> falls back to selected city centroid
  const denied = resolveClientLocationForCity("Pune", null, null);
  assert.equal(denied.fellBack, true);
  assert.deepEqual([denied.lat, denied.lng], CITY_CENTROIDS.Pune);
});

test("PreferencesPanel appears above Live Cart with required safety labels", () => {
  const panelSrc = fs.readFileSync(
    path.resolve("src/components/PreferencesPanel.tsx"),
    "utf8"
  );
  assert.ok(panelSrc.includes("My Food Preferences"));
  assert.ok(panelSrc.includes("Use my current location"));
  assert.ok(panelSrc.includes("We cannot guarantee safety for:"));
  assert.ok(panelSrc.includes("Name-based filtering only — not an allergy guarantee."));

  const pageSrc = fs.readFileSync(path.resolve("src/app/page.tsx"), "utf8");
  const prefIdx = pageSrc.indexOf("<PreferencesPanel");
  const cartIdx = pageSrc.indexOf("<CartPanel");
  assert.ok(prefIdx > 0 && cartIdx > prefIdx, "PreferencesPanel must render above CartPanel");
  assert.ok(pageSrc.includes("!profile.preferences_configured"));
  assert.ok(pageSrc.includes("setProfile(updated)"));
});

test("PreferencesPanel places Price preference between Diet and Allergies using existing default_budget", () => {
  const panelSrc = fs.readFileSync(
    path.resolve("src/components/PreferencesPanel.tsx"),
    "utf8"
  );
  const dietIdx = panelSrc.indexOf("{/* Diet */}");
  const priceIdx = panelSrc.indexOf("Price preference");
  const allergiesIdx = panelSrc.indexOf("{/* Allergies */}");
  assert.ok(
    dietIdx > 0 && priceIdx > dietIdx && allergiesIdx > priceIdx,
    "Price preference must appear between Diet and Allergies"
  );
  assert.ok(panelSrc.includes("Maximum budget per order (₹)"));
  assert.ok(panelSrc.includes("[200, 300, 500, 1000]"));
  assert.ok(panelSrc.includes("validateOptionalWholeBudget"));
  assert.ok(panelSrc.includes("default_budget: budgetCheck.value ?? undefined"));
  assert.ok(panelSrc.includes("clear_default_budget: budgetCheck.value === null"));
  assert.ok(panelSrc.includes("Leave empty for no limit"));
});

test("PreferencesPanel and ProfilePage persist and allow removing untracked allergens", () => {
  const panelSrc = fs.readFileSync(
    path.resolve("src/components/PreferencesPanel.tsx"),
    "utf8"
  );
  assert.ok(panelSrc.includes("customPersistedAllergens"));
  assert.ok(panelSrc.includes("removeCustomAllergen"));
  assert.ok(panelSrc.includes("Untracked allergen(s) active:"));

  const profileSrc = fs.readFileSync(
    path.resolve("src/app/profile/page.tsx"),
    "utf8"
  );
  assert.ok(profileSrc.includes("Remove untracked allergen"));
  assert.ok(profileSrc.includes("We cannot guarantee safety for:"));
});
