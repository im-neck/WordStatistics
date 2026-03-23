from io import BytesIO
import zipfile

from fastapi.testclient import TestClient

from app.main import app


def test_export_report_endpoint_returns_xlsx() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/public/report/export",
            files={"file": ("sample.txt", "Житель дом\nжителем Дом дом\n", "text/plain")},
        )

    assert response.status_code == 200
    assert (
        response.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    workbook = zipfile.ZipFile(BytesIO(response.content))
    sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")

    assert "житель" in sheet
    assert "дом" in sheet
    assert "1,1" in sheet
    assert "1,2" in sheet
