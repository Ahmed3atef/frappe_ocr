"""Test OCR job permissions, page selection, retries, review, and atomic draft application.

The fixture creates a private two-page PDF. Workers run inline with a mocked
queue to keep all database changes in the test transaction.
"""

from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils.file_manager import save_file
from reportlab.pdfgen.canvas import Canvas

from frappe_ocr import api, automation, documents, jobs


class TestOCRJobs(FrappeTestCase):
	def setUp(self):
		super().setUp()
		queue = patch("frappe_ocr.jobs.frappe.enqueue")
		self.enqueue = queue.start()
		self.addCleanup(queue.stop)
		stream = BytesIO()
		pdf = Canvas(stream)
		for text in ["Task: Check invoice", "Task: Check receipt"]:
			pdf.drawString(50, 750, text)
			pdf.showPage()
		pdf.save()
		self.file = save_file("ocr-fixture.pdf", stream.getvalue(), None, None, is_private=1)
		self.addCleanup(self._cleanup_file)

	def _cleanup_file(self):
		if frappe.db.exists("File", self.file.name):
			for name in frappe.get_all("OCR Job", filters={"source_file": self.file.name}, pluck="name"):
				frappe.delete_doc("OCR Job", name, delete_permanently=True)
			self.file.delete(ignore_permissions=True)

	def _run(self, name, generation=1):
		jobs.prepare(name, generation)
		for _ in range(4):
			if api.get_job(name).status != "Processing":
				break
			jobs.process_next(name, generation)
		return api.get_job(name)

	def test_native_pdf_and_review(self):
		created = api.create_job(self.file.name, profile="__text__", page_range="2")
		self.assertEqual(created["status"], "Queued")
		self.assertTrue(self.enqueue.call_args.kwargs["enqueue_after_commit"])
		job = self._run(created["name"])
		self.assertEqual(job.status, "Needs Review", job.error_message)
		self.assertEqual(job.pages[0].raw_text, "Task: Check receipt")
		self.assertEqual(job.pages[0].method, "PDF")
		self.assertEqual(job.progress, 100)
		api.save_review(job.name, pages=[{"idx": 1, "corrected_text": "Reviewed"}])
		self.assertEqual(api.get_job(job.name).pages[0].corrected_text, "Reviewed")
		self.assertEqual(api.complete(job.name)["status"], "Completed")
		with self.assertRaises(frappe.ValidationError):
			api.cancel(job.name)

	def test_cancel_stale_worker_and_retry(self):
		name = api.create_job(self.file.name)["name"]
		jobs.prepare(name, 1)
		jobs.process_next(name, 1)
		api.cancel(name)
		jobs.process_next(name, 1)
		self.assertEqual(api.get_job(name).status, "Cancelled")
		api.retry(name)
		with patch("frappe_ocr.jobs.documents.transcribe", return_value=("Second", "Nuqta")) as read:
			job = self._run(name, 3)
			self.assertEqual(read.call_count, 1)
		self.assertEqual(job.status, "Needs Review", job.error_message)
		self.assertEqual([p.raw_text for p in job.pages], ["Task: Check invoice", "Second"])

	def test_failed_page(self):
		name = api.create_job(self.file.name, page_range="1", force_ocr=1)["name"]
		with patch("frappe_ocr.engine.nuqta.read_page", side_effect=TimeoutError):
			job = self._run(name)
		self.assertEqual(job.status, "Failed")
		self.assertEqual(job.pages[0].attempts, 2)
		self.assertIn("TimeoutError", job.error_message)

	def test_inputs_and_permissions(self):
		self.assertEqual(documents.select_pages("2-3,1,3", 3, 3), [1, 2, 3])
		for invalid in ("0", "1-6", "x", "2-1"):
			self.assertRaises(frappe.ValidationError, documents.select_pages, invalid, 3, 3)
		self.assertRaises(frappe.ValidationError, api.create_job, self.file.name, region=[1, 1, 0, 0])
		name = api.create_job(self.file.name)["name"]
		job = frappe.get_doc("OCR Job", name)
		job.status = "Applied"
		self.assertRaises(frappe.PermissionError, job.save)
		frappe.set_user("Guest")
		try:
			self.assertRaises(frappe.PermissionError, api.get_job, name)
			self.assertRaises(frappe.PermissionError, api.create_job, self.file.name)
		finally:
			frappe.set_user("Administrator")

	def test_apply_once(self):
		profile = frappe.get_doc(
			dict(
				doctype="OCR Profile",
				profile_name="OCR task test",
				target_doctype="ToDo",
				enabled=1,
				allow_create=1,
				mode="as-written",
				mappings=[dict(source_labels="Task", target_field="description", conversion="Text")],
			)
		).insert()
		name = api.create_job(self.file.name, profile.name, page_range="1")["name"]
		job = self._run(name)
		self.assertEqual(job.status, "Needs Review", job.error_message)
		self.assertEqual(job.review_values[0].extracted_value, "Check invoice")
		self.assertRaises(frappe.ValidationError, api.apply, name)
		api.save_review(name, values=[{"idx": 1, "approved": 1}])
		target = api.apply(name)
		self.assertEqual(target, api.apply(name))
		self.assertTrue(
			frappe.db.exists(
				"File", {"attached_to_doctype": "ToDo", "attached_to_name": target["name"], "is_private": 1}
			)
		)
		self.assertEqual(frappe.db.get_value("ToDo", target["name"], "description"), "Check invoice")

	def test_stale_mapping_and_changed_text(self):
		profile = frappe.get_doc(
			dict(
				doctype="OCR Profile",
				profile_name="OCR review changes",
				target_doctype="ToDo",
				enabled=1,
				allow_create=1,
				mode="as-written",
				mappings=[dict(source_labels="Task", target_field="description", conversion="Text")],
			)
		).insert()
		name = api.create_job(self.file.name, profile.name, page_range="1")["name"]
		job = self._run(name)
		api.save_review(name, values=[{"idx": 1, "corrected_value": "Confirmed", "approved": 1}])
		self.assertGreaterEqual(api.statistics()["corrected"], 1)
		self.assertRaises(
			frappe.TimestampMismatchError, api.save_review, name, expected_modified=str(job.modified)
		)
		profile.keywords = "Task"
		profile.save()
		self.assertRaises(frappe.TimestampMismatchError, api.apply, name)
		api.save_review(name, pages=[{"idx": 1, "corrected_text": "Task: Reviewed"}])
		row = api.get_job(name).review_values[0]
		self.assertEqual(row.extracted_value, "Reviewed")
		self.assertFalse(row.approved)

	def test_searchable_pdf(self):
		name = api.create_job(self.file.name, "__text__", page_range="1")["name"]
		job = self._run(name)
		api.export_pdf(name)
		api.cancel(name)
		jobs.render_export(name, job.generation)
		self.assertEqual(api.get_job(name).export_status, "Cancelled")
		api.export_pdf(name)
		jobs.render_export(name, api.get_job(name).generation)
		exported = api.get_job(name)
		self.assertEqual(exported.export_status, "Ready", exported.error_message)
		self.assertTrue(exported.searchable_pdf.startswith("/private/files/"))
		self.assertTrue(
			frappe.db.exists(
				"File", {"attached_to_name": name, "file_url": exported.searchable_pdf, "is_private": 1}
			)
		)

	def test_classification_and_auto_attachment(self):
		profile = frappe.get_doc(
			dict(
				doctype="OCR Profile",
				profile_name="OCR classify",
				target_doctype="ToDo",
				enabled=1,
				allow_update=1,
				mode="as-written",
				keywords="Check receipt",
				auto_process_attachments=1,
				mappings=[dict(source_labels="Task", target_field="description", conversion="Text")],
			)
		).insert()
		job = self._run(api.create_job(self.file.name, page_range="2")["name"])
		self.assertEqual(job.profile, profile.name)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Attachment"}).insert()
		self.enqueue.reset_mock()
		self.file.attached_to_doctype = "ToDo"
		self.file.attached_to_name = todo.name
		automation.on_attachment(self.file)
		self.assertEqual(self.enqueue.call_args.kwargs["profile"], profile.name)

	def test_owner_access(self):
		original = api.create_job(self.file.name)["name"]
		user = frappe.get_doc(
			{
				"doctype": "User",
				"first_name": "OCR",
				"email": "ocr-check@example.invalid",
				"send_welcome_email": 0,
				"roles": [{"role": "OCR User"}],
			}
		).insert()
		frappe.set_user(user.name)
		try:
			self.assertNotIn(original, frappe.get_list("OCR Job", pluck="name"))
			self.assertRaises(frappe.PermissionError, api.get_job, original)
			self.assertRaises(frappe.PermissionError, api.create_job, self.file.name)
			frappe.set_user("Administrator")
			frappe.db.set_value("File", self.file.name, "owner", user.name)
			frappe.set_user(user.name)
			name = api.create_job(self.file.name, profile="__text__")["name"]
			self.assertEqual(self._run(name).status, "Needs Review")
			self.assertIn(name, frappe.get_list("OCR Job", pluck="name"))
		finally:
			frappe.set_user("Administrator")

	def test_engine_selection(self):
		settings = frappe.get_single("OCR Settings")
		original = settings.enable_waraqa, settings.default_engine
		try:
			settings.enable_waraqa = 0
			settings.default_engine = "Nuqta"
			settings.save()
			self.assertEqual(api.engines()["available"], ["Nuqta"])
			self.assertRaises(frappe.ValidationError, api.create_job, self.file.name, engine="Waraqa")
			self.assertRaises(frappe.ValidationError, api.create_job, self.file.name, engine="Unknown")
			settings.enable_waraqa = 1
			self.enqueue.reset_mock()
			settings.save()
			self.assertIn("frappe_ocr.engine.prepare_waraqa", [call.args[0] for call in self.enqueue.call_args_list if call.args])
			self.assertEqual(api.engines()["default_engine"], "Nuqta")
			self.assertRaises(frappe.ValidationError, api.create_job, self.file.name, engine="Waraqa", mode="id")
			profile = frappe.get_doc({"doctype":"OCR Profile","profile_name":"Waraqa text","enabled":1,
				"engine":"Waraqa","mode":"as-written"}).insert()
			job = api.create_job(self.file.name, profile.name, force_ocr=1, page_range="1")
			with patch("frappe_ocr.engine.waraqa.read_page", return_value={"failed":False,"text":"Task: Check"}) as reader:
				result = self._run(job["name"])
			reader.assert_called_once()
			self.assertEqual(result.engine,"Waraqa")
			self.assertEqual(result.pages[0].method, "Waraqa")
			self.assertEqual(result.model_version, "waraqa-v1")
			name = api.create_job(self.file.name,profile.name,engine="Nuqta")["name"]
			self.assertEqual(api.get_job(name).engine, "Nuqta")
			settings.default_engine="Waraqa"
			settings.save()
			name = api.create_job(self.file.name,"__text__")["name"]
			self.assertEqual(api.get_job(name).engine, "Waraqa")
		finally:
			settings.enable_waraqa,settings.default_engine=original
			settings.save()

	def test_private_email_intake(self):
		self.file.attached_to_doctype="Communication"
		self.file.attached_to_name="OCR email"
		mail=frappe._dict(sent_or_received="Received",communication_medium="Email",
			email_account="Invoices",check_permission=lambda _:None)
		settings=frappe._dict(email_account="Invoices",email_profile="Supplier Invoice")
		with (
			patch("frappe_ocr.automation.frappe.get_doc",side_effect=[self.file,mail,self.file,mail]),
			patch("frappe_ocr.automation.frappe.get_single",return_value=settings),
			patch("frappe_ocr.automation.create_job") as create,
		):
			automation.queue_email(self.file.name)
			create.assert_called_once_with(self.file.name,"Supplier Invoice")
			mail.sent_or_received="Sent"
			automation.queue_email(self.file.name)
			create.assert_called_once()

	def test_expiration_preserves_source(self):
		name=api.create_job(self.file.name,profile="__text__")["name"]
		api.cancel(name)
		frappe.db.set_value("OCR Job",name,"modified","2001-01-01",update_modified=False)
		with patch("frappe_ocr.automation.frappe.db.get_single_value",return_value=3650):
			automation.cleanup()
		self.assertFalse(frappe.db.exists("OCR Job",name))
		self.assertTrue(frappe.db.exists("File",self.file.name))
