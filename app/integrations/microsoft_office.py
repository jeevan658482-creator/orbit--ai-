"""Microsoft Office connector (Word, Excel, PowerPoint) via local OpenXML and COM detection."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from app.automation.files import ControlledFileManager
from app.core.contracts import Capability
from app.integrations.base import (
    ApplicationConnector,
    ConnectorActionSpec,
    IntegrationMethod,
    IntegrationStatus,
)
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import (
    ProtectedPathGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)


@dataclass(frozen=True, slots=True)
class OfficeDetectionStatus:
    """Detected availability of Microsoft Office desktop apps and OpenXML libraries."""

    word_installed: bool
    excel_installed: bool
    powerpoint_installed: bool
    com_available: bool
    openxml_ready: bool


def detect_microsoft_office() -> OfficeDetectionStatus:
    """Detect whether desktop Word/Excel/PowerPoint and local OpenXML packages exist."""
    word = False
    excel = False
    ppt = False
    com_ok = False

    if sys.platform == "win32":
        try:
            import winreg

            for prog_id, target in (
                ("Word.Application", "word"),
                ("Excel.Application", "excel"),
                ("PowerPoint.Application", "ppt"),
            ):
                try:
                    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id):
                        if target == "word":
                            word = True
                        elif target == "excel":
                            excel = True
                        else:
                            ppt = True
                except OSError:
                    pass
        except Exception:
            pass
        try:
            import win32com.client  # type: ignore # noqa: F401

            com_ok = True
        except Exception:
            com_ok = False

    try:
        import docx  # noqa: F401
        import openpyxl  # noqa: F401
        import pptx  # noqa: F401

        openxml_ready = True
    except Exception:
        openxml_ready = False

    return OfficeDetectionStatus(
        word_installed=word,
        excel_installed=excel,
        powerpoint_installed=ppt,
        com_available=com_ok,
        openxml_ready=openxml_ready,
    )


class MicrosoftOfficeConnector(ApplicationConnector):
    """Modular connector for Word, Excel, and PowerPoint documents inside allowed folders."""

    connector_id = "microsoft_office"
    app_name = "Microsoft Office"
    category = "microsoft_office"
    capabilities = (
        "Create and read Word (.docx) documents",
        "Insert and format Word paragraphs and headings",
        "Create, read, and update Excel (.xlsx) cells and tables",
        "Create PowerPoint (.pptx) presentations and slides",
    )
    integration_methods = (IntegrationMethod.WINDOWS_UIA, IntegrationMethod.OFFICIAL_API)
    required_permissions = (Capability.FILES_READ, Capability.FILES_WRITE)
    auth_requirements = (
        "Local OpenXML file generation works without Microsoft Office installed; "
        "requires File Read/Write permission on allowed folders."
    )

    def __init__(
        self,
        *,
        policy: PermissionPolicy,
        detector: Callable[[], OfficeDetectionStatus] | None = None,
    ) -> None:
        self._policy = policy
        self._detector = detector or detect_microsoft_office
        self._files = ControlledFileManager(policy)

    @property
    def supported_actions(self) -> tuple[ConnectorActionSpec, ...]:
        return (
            ConnectorActionSpec(
                action_id="office_detect",
                name="Detect Microsoft Office",
                description="Inspect Microsoft Office desktop installation and OpenXML support.",
                required_capability=Capability.APP_CONTROL,
            ),
            ConnectorActionSpec(
                action_id="word_create_document",
                name="Word: Create Document",
                description="Create a Word (.docx) file in an allowed folder.",
                required_capability=Capability.FILES_WRITE,
                required_args=("path",),
                allowed_args=("title", "paragraphs", "heading_level"),
            ),
            ConnectorActionSpec(
                action_id="word_read_document",
                name="Word: Read Document",
                description="Read paragraphs from an allowed Word (.docx) document.",
                required_capability=Capability.FILES_READ,
                required_args=("path",),
            ),
            ConnectorActionSpec(
                action_id="word_append_text",
                name="Word: Insert/Format Text",
                description="Append formatted heading or paragraph text to an existing .docx file.",
                required_capability=Capability.FILES_WRITE,
                required_args=("path", "text"),
                allowed_args=("heading", "bold", "italic"),
            ),
            ConnectorActionSpec(
                action_id="excel_create_workbook",
                name="Excel: Create Spreadsheet",
                description="Create an Excel (.xlsx) workbook with optional initial rows.",
                required_capability=Capability.FILES_WRITE,
                required_args=("path",),
                allowed_args=("sheet_name", "rows"),
            ),
            ConnectorActionSpec(
                action_id="excel_read_range",
                name="Excel: Read Cells",
                description="Read a cell range from an allowed Excel (.xlsx) spreadsheet.",
                required_capability=Capability.FILES_READ,
                required_args=("path",),
                allowed_args=("sheet_name", "cell_range"),
            ),
            ConnectorActionSpec(
                action_id="excel_update_cells",
                name="Excel: Update Cells",
                description="Write tabular rows or specific cell coordinates into an .xlsx workbook.",
                required_capability=Capability.FILES_WRITE,
                required_args=("path",),
                allowed_args=("sheet_name", "cell_updates", "append_rows"),
            ),
            ConnectorActionSpec(
                action_id="powerpoint_create_presentation",
                name="PowerPoint: Create Presentation",
                description="Create a PowerPoint (.pptx) file with optional title slide.",
                required_capability=Capability.FILES_WRITE,
                required_args=("path",),
                allowed_args=("title", "subtitle"),
            ),
            ConnectorActionSpec(
                action_id="powerpoint_add_slide",
                name="PowerPoint: Add Slide",
                description="Add a slide with title and bullet/body lines to a .pptx presentation.",
                required_capability=Capability.FILES_WRITE,
                required_args=("path", "slide_title"),
                allowed_args=("bullets", "body_text"),
            ),
        )

    def get_status(self) -> tuple[IntegrationStatus, str]:
        if not self.enabled:
            return IntegrationStatus.DISCONNECTED, "Disabled in Integrations settings."
        det = self._detector()
        if not det.openxml_ready and not (det.word_installed or det.excel_installed or det.powerpoint_installed):
            return (
                IntegrationStatus.CONFIGURATION_REQUIRED,
                "Neither OpenXML libraries nor desktop Microsoft Office detected.",
            )
        read_lvl = self._policy.get_level(Capability.FILES_READ)
        write_lvl = self._policy.get_level(Capability.FILES_WRITE)
        if read_lvl == PermissionLevel.DENIED and write_lvl == PermissionLevel.DENIED:
            return (
                IntegrationStatus.PERMISSION_REQUIRED,
                "File Read and File Write permissions are currently denied.",
            )
        desktop_apps = [
            name
            for name, ok in (
                ("Word", det.word_installed),
                ("Excel", det.excel_installed),
                ("PowerPoint", det.powerpoint_installed),
            )
            if ok
        ]
        if desktop_apps:
            return (
                IntegrationStatus.CONNECTED,
                f"Desktop Office detected ({', '.join(desktop_apps)}); local OpenXML ready.",
            )
        return (
            IntegrationStatus.CONNECTED,
            "Local OpenXML document generation ready (desktop Microsoft Office not installed).",
        )

    def _validate_office_path(self, raw_path: str, expected_ext: str) -> Path:
        resolved = ProtectedPathGuard.validate_allowed_path(
            raw_path,
            allowed_directories=self._policy.allowed_directories,
            extra_protected_folders=self._policy.protected_folders,
        )
        if resolved.suffix.lower() != expected_ext:
            resolved = resolved.with_suffix(expected_ext)
        return resolved

    def execute_action(self, action_id: str, arguments: Mapping[str, object]) -> object:
        self.validate_action(action_id, arguments)

        if action_id == "office_detect":
            det = self._detector()
            return {
                "word_installed": det.word_installed,
                "excel_installed": det.excel_installed,
                "powerpoint_installed": det.powerpoint_installed,
                "com_available": det.com_available,
                "openxml_ready": det.openxml_ready,
            }

        if action_id == "word_create_document":
            import docx

            target = self._validate_office_path(str(arguments["path"]), ".docx")
            target.parent.mkdir(parents=True, exist_ok=True)
            document = docx.Document()
            title = str(arguments.get("title", "")).strip()
            if title:
                level = max(0, min(int(arguments.get("heading_level", 1)), 4))
                document.add_heading(title, level=level)
            for para in _coerce_str_list(arguments.get("paragraphs")):
                document.add_paragraph(para)
            document.save(str(target))
            return {"status": "created", "path": str(target)}

        if action_id == "word_read_document":
            import docx

            target = self._validate_office_path(str(arguments["path"]), ".docx")
            if not target.exists():
                raise FileNotFoundError(f"Word document not found: {target}")
            document = docx.Document(str(target))
            lines = [p.text for p in document.paragraphs if p.text.strip()]
            return {
                "path": str(target),
                "paragraph_count": len(lines),
                "content": UntrustedContent(
                    source=TrustSource.DOCUMENT,
                    content="\n".join(lines),
                    origin=str(target),
                ),
            }

        if action_id == "word_append_text":
            import docx

            target = self._validate_office_path(str(arguments["path"]), ".docx")
            document = docx.Document(str(target)) if target.exists() else docx.Document()
            target.parent.mkdir(parents=True, exist_ok=True)
            heading = str(arguments.get("heading", "")).strip()
            if heading:
                document.add_heading(heading, level=2)
            para = document.add_paragraph()
            run = para.add_run(str(arguments["text"]))
            run.bold = bool(arguments.get("bold", False))
            run.italic = bool(arguments.get("italic", False))
            document.save(str(target))
            return {"status": "updated", "path": str(target), "paragraph_count": len(document.paragraphs)}

        if action_id == "excel_create_workbook":
            import openpyxl

            target = self._validate_office_path(str(arguments["path"]), ".xlsx")
            target.parent.mkdir(parents=True, exist_ok=True)
            wb = openpyxl.Workbook()
            ws = wb.active
            sheet_name = str(arguments.get("sheet_name", "")).strip()
            if sheet_name:
                ws.title = sheet_name[:31]
            rows = _coerce_rows(arguments.get("rows"))
            for row in rows:
                ws.append(row)
            wb.save(str(target))
            return {"status": "created", "path": str(target), "sheet": ws.title, "rows_written": len(rows)}

        if action_id == "excel_read_range":
            import openpyxl

            target = self._validate_office_path(str(arguments["path"]), ".xlsx")
            if not target.exists():
                raise FileNotFoundError(f"Excel workbook not found: {target}")
            wb = openpyxl.load_workbook(str(target), data_only=True)
            sheet_name = str(arguments.get("sheet_name", "")).strip()
            ws = wb[sheet_name] if sheet_name and sheet_name in wb.sheetnames else wb.active
            cell_range = str(arguments.get("cell_range", "")).strip()
            if cell_range:
                data = [[cell.value for cell in row] for row in ws[cell_range]]
            else:
                data = [list(row) for row in ws.iter_rows(values_only=True)]
            wb.close()
            return {
                "path": str(target),
                "sheet": ws.title,
                "content": UntrustedContent(
                    source=TrustSource.DOCUMENT,
                    content=json.dumps(data, default=str),
                    origin=str(target),
                ),
                "rows": data,
            }

        if action_id == "excel_update_cells":
            import openpyxl

            target = self._validate_office_path(str(arguments["path"]), ".xlsx")
            wb = openpyxl.load_workbook(str(target)) if target.exists() else openpyxl.Workbook()
            target.parent.mkdir(parents=True, exist_ok=True)
            sheet_name = str(arguments.get("sheet_name", "")).strip()
            if sheet_name:
                ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.create_sheet(sheet_name[:31])
            else:
                ws = wb.active
            updates = arguments.get("cell_updates")
            updated_count = 0
            if isinstance(updates, Mapping):
                for coord, val in updates.items():
                    ws[str(coord)] = val
                    updated_count += 1
            for row in _coerce_rows(arguments.get("append_rows")):
                ws.append(row)
                updated_count += 1
            wb.save(str(target))
            wb.close()
            return {"status": "updated", "path": str(target), "sheet": ws.title, "updates": updated_count}

        if action_id == "powerpoint_create_presentation":
            import pptx

            target = self._validate_office_path(str(arguments["path"]), ".pptx")
            target.parent.mkdir(parents=True, exist_ok=True)
            prs = pptx.Presentation()
            title = str(arguments.get("title", "")).strip()
            subtitle = str(arguments.get("subtitle", "")).strip()
            if title or subtitle:
                slide = prs.slides.add_slide(prs.slide_layouts[0])
                if slide.shapes.title:
                    slide.shapes.title.text = title
                if len(slide.placeholders) > 1:
                    slide.placeholders[1].text = subtitle
            prs.save(str(target))
            return {"status": "created", "path": str(target), "slide_count": len(prs.slides)}

        if action_id == "powerpoint_add_slide":
            import pptx

            target = self._validate_office_path(str(arguments["path"]), ".pptx")
            prs = pptx.Presentation(str(target)) if target.exists() else pptx.Presentation()
            target.parent.mkdir(parents=True, exist_ok=True)
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            if slide.shapes.title:
                slide.shapes.title.text = str(arguments["slide_title"])
            body_lines: list[str] = []
            body_text = str(arguments.get("body_text", "")).strip()
            if body_text:
                body_lines.append(body_text)
            body_lines.extend(_coerce_str_list(arguments.get("bullets")))
            if len(slide.placeholders) > 1 and body_lines:
                tf = slide.placeholders[1].text_frame
                tf.text = body_lines[0]
                for item in body_lines[1:]:
                    p = tf.add_paragraph()
                    p.text = item
            prs.save(str(target))
            return {"status": "updated", "path": str(target), "slide_count": len(prs.slides)}

        raise SecurityBoundaryError(f"Unhandled Microsoft Office action '{action_id}'.")


def _coerce_str_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [line for line in value.splitlines() if line.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [str(value)]


def _coerce_rows(value: object) -> list[list[object]]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        rows: list[list[object]] = []
        for item in value:
            if isinstance(item, (list, tuple)):
                rows.append(list(item))
            else:
                rows.append([item])
        return rows
    return [[value]]
