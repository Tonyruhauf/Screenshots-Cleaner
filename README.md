# Screenshot Cleaner

## Build without installing Python on your PC

1. Create a GitHub repository.
2. Upload `screenshot_cleaner.py` and the `.github` folder.
3. Open the repository's **Actions** tab.
4. Select **Build Windows EXE**.
5. Click **Run workflow**.
6. When the workflow finishes, open the completed run.
7. Download the artifact named **ScreenshotCleaner-Windows**.
8. Extract it and run `ScreenshotCleaner.exe`.

Python and Pillow are installed only on GitHub's temporary Windows build machine.
Nothing needs to be installed on your PC.

The program moves files to `_ScreenshotReviewTrash` instead of permanently deleting them.
