#!/usr/bin/env python3
"""Automate inverter-portal checks and write results back to Google Sheets.

Workflow:
1. Read rows from Google Sheets with Manufacturer + Project Name.
2. Log in to the matching inverter partner portal.
3. Open the project's production page and collect chart data (or screenshots).
4. Send the observations to an AI assessor.
5. Update the sheet with `good` or `needs attention` plus notes.

The portal interactions are intentionally selector-driven via environment variables,
so you can adapt quickly if portal DOM changes.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

import gspread
from openai import OpenAI
from playwright.sync_api import Browser, Page, sync_playwright


@dataclass
class SheetConfig:
    spreadsheet_id: str
    worksheet_name: str
    manufacturer_column: str = "inverter_manufacturer"
    project_column: str = "project_name"
    result_column: str = "status"
    notes_column: str = "notes"


@dataclass
class PortalReview:
    manufacturer: str
    project_name: str
    observations: str
    decision: str
    rationale: str


class PortalClient:
    """Base class for manufacturer-specific portal interactions."""

    manufacturer: str

    def __init__(self, page: Page):
        self.page = page

    def login(self) -> None:
        raise NotImplementedError

    def open_project(self, project_name: str) -> None:
        raise NotImplementedError

    def extract_observations(self, project_name: str) -> str:
        raise NotImplementedError


class QCellsPortalClient(PortalClient):
    manufacturer = "qcells"

    def login(self) -> None:
        url = env("QCELLS_PORTAL_URL")
        self.page.goto(url, wait_until="domcontentloaded")
        self.page.fill(env("QCELLS_USER_SELECTOR"), env("QCELLS_USERNAME"))
        self.page.fill(env("QCELLS_PASS_SELECTOR"), env("QCELLS_PASSWORD"))
        self.page.click(env("QCELLS_SUBMIT_SELECTOR"))
        self.page.wait_for_load_state("networkidle")

    def open_project(self, project_name: str) -> None:
        self.page.fill(env("QCELLS_SEARCH_SELECTOR"), project_name)
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(1500)
        self.page.click(env("QCELLS_PROJECT_LINK_SELECTOR").replace("{project}", project_name))
        self.page.wait_for_load_state("networkidle")

    def extract_observations(self, project_name: str) -> str:
        graph_selector = env("QCELLS_GRAPH_SELECTOR")
        text_selector = os.getenv("QCELLS_GRAPH_TEXT_SELECTOR", "")
        self.page.wait_for_selector(graph_selector, timeout=15_000)

        screenshot_path = f"artifacts/{slugify(project_name)}_qcells.png"
        os.makedirs("artifacts", exist_ok=True)
        self.page.locator(graph_selector).screenshot(path=screenshot_path)

        observations = [f"Graph screenshot path: {screenshot_path}"]
        if text_selector:
            text_dump = self.page.locator(text_selector).all_text_contents()
            observations.append("Chart text: " + " | ".join(text_dump))
        return "\n".join(observations)


class EnphasePortalClient(PortalClient):
    manufacturer = "enphase"

    def login(self) -> None:
        url = env("ENPHASE_PORTAL_URL")
        self.page.goto(url, wait_until="domcontentloaded")
        self.page.fill(env("ENPHASE_USER_SELECTOR"), env("ENPHASE_USERNAME"))
        self.page.fill(env("ENPHASE_PASS_SELECTOR"), env("ENPHASE_PASSWORD"))
        self.page.click(env("ENPHASE_SUBMIT_SELECTOR"))
        self.page.wait_for_load_state("networkidle")

    def open_project(self, project_name: str) -> None:
        self.page.fill(env("ENPHASE_SEARCH_SELECTOR"), project_name)
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(1500)
        self.page.click(env("ENPHASE_PROJECT_LINK_SELECTOR").replace("{project}", project_name))
        self.page.wait_for_load_state("networkidle")

    def extract_observations(self, project_name: str) -> str:
        graph_selector = env("ENPHASE_GRAPH_SELECTOR")
        text_selector = os.getenv("ENPHASE_GRAPH_TEXT_SELECTOR", "")
        self.page.wait_for_selector(graph_selector, timeout=15_000)

        screenshot_path = f"artifacts/{slugify(project_name)}_enphase.png"
        os.makedirs("artifacts", exist_ok=True)
        self.page.locator(graph_selector).screenshot(path=screenshot_path)

        observations = [f"Graph screenshot path: {screenshot_path}"]
        if text_selector:
            text_dump = self.page.locator(text_selector).all_text_contents()
            observations.append("Chart text: " + " | ".join(text_dump))
        return "\n".join(observations)


def env(key: str) -> str:
    value = os.getenv(key)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {key}")
    return value


def slugify(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")


def load_sheet(config: SheetConfig):
    gc = gspread.service_account(filename=env("GOOGLE_APPLICATION_CREDENTIALS"))
    worksheet = gc.open_by_key(config.spreadsheet_id).worksheet(config.worksheet_name)
    records = worksheet.get_all_records()
    return worksheet, records


def assess_with_ai(project_name: str, observations: str) -> tuple[str, str]:
    client = OpenAI(api_key=env("OPENAI_API_KEY"))
    prompt = (
        "You are a solar monitoring analyst. Determine if this project's production "
        "trend looks healthy. Reply with JSON: {decision: good|needs attention, rationale}.\n\n"
        f"Project: {project_name}\nObservations:\n{observations}"
    )
    response = client.responses.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        input=prompt,
        temperature=0,
    )
    text = response.output_text.strip()
    try:
        payload = json.loads(text)
        decision = payload["decision"].strip().lower()
        rationale = payload["rationale"].strip()
    except Exception:
        decision = "needs attention"
        rationale = f"AI output was non-JSON; raw output: {text[:500]}"

    if decision not in {"good", "needs attention"}:
        decision = "needs attention"
        rationale = f"Unexpected decision value; raw output: {text[:500]}"
    return decision, rationale


def normalize_manufacturer(raw: str) -> str:
    value = raw.strip().lower()
    aliases = {
        "qcells": "qcells",
        "q cells": "qcells",
        "hanwha qcells": "qcells",
        "enphase": "enphase",
        "enphase energy": "enphase",
    }
    return aliases.get(value, value)


def select_portal_client(manufacturer: str, page: Page) -> PortalClient:
    mfg = normalize_manufacturer(manufacturer)
    if mfg == "qcells":
        return QCellsPortalClient(page)
    if mfg == "enphase":
        return EnphasePortalClient(page)
    raise ValueError(f"Unsupported manufacturer: {manufacturer}")


def update_sheet_row(worksheet, row_idx: int, config: SheetConfig, status: str, notes: str) -> None:
    headers = worksheet.row_values(1)
    header_to_idx: Dict[str, int] = {h.strip().lower(): i + 1 for i, h in enumerate(headers)}

    result_col = header_to_idx[config.result_column.lower()]
    notes_col = header_to_idx[config.notes_column.lower()]

    worksheet.update_cell(row_idx, result_col, status)
    worksheet.update_cell(row_idx, notes_col, notes)


def process_sheet(config: SheetConfig) -> List[PortalReview]:
    worksheet, records = load_sheet(config)
    reviews: List[PortalReview] = []

    with sync_playwright() as p:
        browser: Browser = p.chromium.launch(headless=os.getenv("HEADLESS", "true") == "true")
        page = browser.new_page()

        cached_clients: Dict[str, PortalClient] = {}

        for offset, row in enumerate(records, start=2):
            manufacturer = str(row.get(config.manufacturer_column, "")).strip()
            project_name = str(row.get(config.project_column, "")).strip()
            existing_status = str(row.get(config.result_column, "")).strip().lower()

            if not manufacturer or not project_name:
                continue

            if existing_status in {"good", "needs attention"} and os.getenv("RECHECK_EXISTING", "false") != "true":
                continue

            try:
                key = normalize_manufacturer(manufacturer)
                client = cached_clients.get(key)
                if not client:
                    client = select_portal_client(manufacturer, page)
                    client.login()
                    cached_clients[key] = client

                client.open_project(project_name)
                observations = client.extract_observations(project_name)
                decision, rationale = assess_with_ai(project_name, observations)

                update_sheet_row(worksheet, offset, config, decision, rationale)
                reviews.append(
                    PortalReview(
                        manufacturer=manufacturer,
                        project_name=project_name,
                        observations=observations,
                        decision=decision,
                        rationale=rationale,
                    )
                )
                time.sleep(0.5)
            except Exception as exc:
                msg = f"Automation error: {exc}"
                update_sheet_row(worksheet, offset, config, "needs attention", msg)
                reviews.append(
                    PortalReview(
                        manufacturer=manufacturer,
                        project_name=project_name,
                        observations="",
                        decision="needs attention",
                        rationale=msg,
                    )
                )

        browser.close()
    return reviews


def main() -> None:
    config = SheetConfig(
        spreadsheet_id=env("GOOGLE_SHEET_ID"),
        worksheet_name=env("GOOGLE_WORKSHEET_NAME"),
        manufacturer_column=os.getenv("SHEET_MANUFACTURER_COLUMN", "inverter_manufacturer"),
        project_column=os.getenv("SHEET_PROJECT_COLUMN", "project_name"),
        result_column=os.getenv("SHEET_RESULT_COLUMN", "status"),
        notes_column=os.getenv("SHEET_NOTES_COLUMN", "notes"),
    )

    reviews = process_sheet(config)
    print(json.dumps([r.__dict__ for r in reviews], indent=2))


if __name__ == "__main__":
    main()
