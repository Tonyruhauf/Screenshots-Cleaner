import hashlib
import math
import os
import shutil
import threading
import tkinter as tk
from collections import defaultdict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

try:
	from PIL import Image, ImageTk, ImageOps
except ImportError:
	raise SystemExit(
		"Missing Pillow.\n\n"
		"Install it with:\n"
		"python -m pip install Pillow"
	)

IMAGE_EXTENSIONS = {
	".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"
}

TRASH_FOLDER = "_ScreenshotReviewTrash"
THUMBNAIL_SIZE = 180
HASH_SIZE = 16
SIMILARITY_THRESHOLD = 8


def iter_images(folder):
	for path in folder.rglob("*"):
		if not path.is_file():
			continue
		if TRASH_FOLDER in path.parts:
			continue
		if path.suffix.lower() in IMAGE_EXTENSIONS:
			yield path


def file_hash(path):
	hasher = hashlib.sha256()
	with path.open("rb") as file:
		while True:
			chunk = file.read(1024 * 1024)
			if not chunk:
				break
			hasher.update(chunk)
	return hasher.hexdigest()


def average_hash(path):
	with Image.open(path) as image:
		image = ImageOps.exif_transpose(image).convert("L")
		image.thumbnail((HASH_SIZE, HASH_SIZE), Image.Resampling.LANCZOS)

		canvas = Image.new("L", (HASH_SIZE, HASH_SIZE), 0)
		x = (HASH_SIZE - image.width) // 2
		y = (HASH_SIZE - image.height) // 2
		canvas.paste(image, (x, y))

		pixels = list(canvas.getdata())
		average = sum(pixels) / len(pixels)

		return sum(
			1 << index
			for index, pixel in enumerate(pixels)
			if pixel >= average
		)


def hamming_distance(first, second):
	return (first ^ second).bit_count()


def make_thumbnail(path):
	with Image.open(path) as image:
		image = ImageOps.exif_transpose(image).convert("RGB")
		image.thumbnail((THUMBNAIL_SIZE, THUMBNAIL_SIZE), Image.Resampling.LANCZOS)

		canvas = Image.new("RGB", (THUMBNAIL_SIZE, THUMBNAIL_SIZE), "white")
		x = (THUMBNAIL_SIZE - image.width) // 2
		y = (THUMBNAIL_SIZE - image.height) // 2
		canvas.paste(image, (x, y))

		return ImageTk.PhotoImage(canvas)


class ScreenshotCleaner:
	def __init__(self, root):
		self.root = root
		self.root.title("Screenshot Cleaner")
		self.root.geometry("1100x750")
		self.root.minsize(800, 600)

		self.folder = None
		self.images = []
		self.exact_groups = []
		self.similar_groups = []
		self.review_images = []
		self.current_index = 0
		self.current_group = None
		self.current_photo = None
		self.pending_action = None
		self.scanning = False

		self.build_ui()
		self.root.bind("<Right>", lambda event: self.next_item())
		self.root.bind("<Left>", lambda event: self.previous_item())
		self.root.bind("<Delete>", lambda event: self.move_current_to_trash())
		self.root.bind("<k>", lambda event: self.keep_current())
		self.root.bind("<K>", lambda event: self.keep_current())
		self.root.bind("<r>", lambda event: self.mark_review())
		self.root.bind("<R>", lambda event: self.mark_review())

	def build_ui(self):
		top = ttk.Frame(self.root, padding=10)
		top.pack(fill="x")

		self.select_button = ttk.Button(
			top,
			text="Select screenshot folder",
			command=self.select_folder
		)
		self.select_button.pack(side="left")

		self.scan_button = ttk.Button(
			top,
			text="Analyze",
			command=self.start_scan,
			state="disabled"
		)
		self.scan_button.pack(side="left", padx=(8, 0))

		self.status = ttk.Label(top, text="No folder selected.")
		self.status.pack(side="left", padx=15)

		self.progress = ttk.Progressbar(top, mode="determinate")
		self.progress.pack(side="right", fill="x", expand=True)

		toolbar = ttk.Frame(self.root, padding=(10, 0, 10, 10))
		toolbar.pack(fill="x")

		self.mode_label = ttk.Label(toolbar, text="Analysis")
		self.mode_label.pack(side="left")

		self.trash_button = ttk.Button(
			toolbar,
			text="Move current to _Trash",
			command=self.move_current_to_trash,
			state="disabled"
		)
		self.trash_button.pack(side="right")

		self.keep_button = ttk.Button(
			toolbar,
			text="Keep",
			command=self.keep_current,
			state="disabled"
		)
		self.keep_button.pack(side="right", padx=5)

		self.review_button = ttk.Button(
			toolbar,
			text="Review later",
			command=self.mark_review,
			state="disabled"
		)
		self.review_button.pack(side="right")

		self.viewer = ttk.Frame(self.root, padding=10)
		self.viewer.pack(fill="both", expand=True)

		self.image_label = ttk.Label(
			self.viewer,
			text="Select a folder, then click Analyze.",
			anchor="center"
		)
		self.image_label.pack(fill="both", expand=True)

		self.filename_label = ttk.Label(
			self.root,
			text="",
			anchor="center"
		)
		self.filename_label.pack(fill="x", padx=10)

		self.help_label = ttk.Label(
			self.root,
			text="← / → navigate    K = keep    R = review later    Delete = move to _Trash"
		)
		self.help_label.pack(pady=(0, 10))

	def select_folder(self):
		folder = filedialog.askdirectory(title="Select your screenshot folder")
		if not folder:
			return

		self.folder = Path(folder)
		self.status.config(text=str(self.folder))
		self.scan_button.config(state="normal")

	def start_scan(self):
		if self.scanning or not self.folder:
			return

		self.scanning = True
		self.scan_button.config(state="disabled")
		self.select_button.config(state="disabled")
		self.progress["value"] = 0
		self.status.config(text="Scanning...")
		thread = threading.Thread(target=self.scan, daemon=True)
		thread.start()

	def scan(self):
		try:
			images = list(iter_images(self.folder))
			self.root.after(0, self.set_progress_max, len(images))

			exact = defaultdict(list)
			phashes = []

			for index, path in enumerate(images):
				try:
					exact[file_hash(path)].append(path)
					phashes.append((path, average_hash(path)))
				except Exception:
					pass

				self.root.after(0, self.update_progress, index + 1)

			exact_groups = [
				paths for paths in exact.values()
				if len(paths) > 1
			]

			similar_groups = self.find_similar_groups(phashes)

			self.images = images
			self.exact_groups = exact_groups
			self.similar_groups = similar_groups

			exact_duplicate_count = sum(
				len(group) - 1 for group in exact_groups
			)

			self.root.after(
				0,
				self.scan_finished,
				len(images),
				exact_duplicate_count,
				len(similar_groups)
			)
		except Exception as error:
			self.root.after(0, self.scan_failed, str(error))

	def find_similar_groups(self, phashes):
		parent = list(range(len(phashes)))

		def find(index):
			while parent[index] != index:
				parent[index] = parent[parent[index]]
				index = parent[index]
			return index

		def union(first, second):
			first_root = find(first)
			second_root = find(second)
			if first_root != second_root:
				parent[second_root] = first_root

		# Comparing every pair would become expensive with thousands of images.
		# Bucketing by the first half of the hash reduces comparisons substantially.
		buckets = defaultdict(list)

		for index, (_, image_hash) in enumerate(phashes):
			key = image_hash >> 64
			buckets[key].append(index)

		for bucket in buckets.values():
			if len(bucket) < 2:
				continue

			for left in range(len(bucket)):
				for right in range(left + 1, len(bucket)):
					first = bucket[left]
					second = bucket[right]

					if hamming_distance(
						phashes[first][1],
						phashes[second][1]
					) <= SIMILARITY_THRESHOLD:
						union(first, second)

		groups = defaultdict(list)

		for index, (path, _) in enumerate(phashes):
			groups[find(index)].append(path)

		return [
			paths for paths in groups.values()
			if len(paths) > 1
		]

	def set_progress_max(self, maximum):
		self.progress["maximum"] = max(maximum, 1)

	def update_progress(self, value):
		self.progress["value"] = value

	def scan_finished(self, total, duplicates, similar):
		self.scanning = False
		self.scan_button.config(state="normal")
		self.select_button.config(state="normal")
		self.status.config(
			text=(
				f"{total} images | "
				f"{duplicates} exact duplicates | "
				f"{similar} similar groups"
			)
		)

		self.review_images = [
			path
			for group in self.exact_groups
			for path in group[1:]
		]

		if self.similar_groups:
			self.current_group = self.similar_groups[0]
			self.current_index = 0
			self.mode_label.config(
				text=f"Similar group 1/{len(self.similar_groups)}"
			)
			self.show_current()
		else:
			self.mode_label.config(text="No similar groups found.")

		self.enable_review_buttons()

	def scan_failed(self, error):
		self.scanning = False
		self.scan_button.config(state="normal")
		self.select_button.config(state="normal")
		messagebox.showerror("Analysis failed", error)

	def enable_review_buttons(self):
		self.trash_button.config(state="normal")
		self.keep_button.config(state="normal")
		self.review_button.config(state="normal")

	def show_current(self):
		if not self.current_group:
			return

		if self.current_index >= len(self.current_group):
			self.next_group()
			return

		path = self.current_group[self.current_index]

		try:
			self.current_photo = make_thumbnail(path)
			self.image_label.config(image=self.current_photo, text="")
			self.filename_label.config(
				text=(
					f"{self.current_index + 1}/{len(self.current_group)}\n"
					f"{path.name}\n"
					f"{path}"
				)
			)
		except Exception as error:
			self.image_label.config(
				image="",
				text=f"Could not display image:\n{error}"
			)

	def next_item(self):
		if not self.current_group:
			return

		self.current_index += 1

		if self.current_index >= len(self.current_group):
			self.next_group()
		else:
			self.show_current()

	def previous_item(self):
		if not self.current_group:
			return

		self.current_index = max(0, self.current_index - 1)
		self.show_current()

	def next_group(self):
		if not self.similar_groups:
			self.current_group = None
			self.mode_label.config(text="Finished")
			self.image_label.config(
				image="",
				text="No more similar groups."
			)
			return

		try:
			current_group_index = self.similar_groups.index(self.current_group)
		except ValueError:
			current_group_index = -1

		next_index = current_group_index + 1

		if next_index >= len(self.similar_groups):
			self.current_group = None
			self.mode_label.config(text="Finished")
			self.image_label.config(
				image="",
				text=(
					"Similar-group review finished.\n\n"
					"You can safely review _Trash before emptying it."
				)
			)
			self.filename_label.config(text="")
			return

		self.current_group = self.similar_groups[next_index]
		self.current_index = 0
		self.mode_label.config(
			text=(
				f"Similar group {next_index + 1}/"
				f"{len(self.similar_groups)}"
			)
		)
		self.show_current()

	def move_current_to_trash(self):
		if not self.current_group:
			return

		path = self.current_group[self.current_index]
		trash = self.folder / TRASH_FOLDER
		trash.mkdir(exist_ok=True)

		destination = trash / path.name
		counter = 1

		while destination.exists():
			destination = trash / f"{path.stem}_{counter}{path.suffix}"
			counter += 1

		try:
			shutil.move(str(path), str(destination))
			self.current_group.pop(self.current_index)

			if not self.current_group:
				self.remove_current_group()
			else:
				if self.current_index >= len(self.current_group):
					self.current_index = len(self.current_group) - 1
				self.show_current()
		except Exception as error:
			messagebox.showerror("Move failed", str(error))

	def remove_current_group(self):
		try:
			self.similar_groups.remove(self.current_group)
		except ValueError:
			pass

		self.next_group()

	def keep_current(self):
		self.next_item()

	def mark_review(self):
		if not self.current_group:
			return

		self.next_item()


def main():
	root = tk.Tk()
	ScreenshotCleaner(root)
	root.mainloop()


if __name__ == "__main__":
	main()
