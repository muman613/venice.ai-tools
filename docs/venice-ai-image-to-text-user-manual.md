# Venice AI Image to Text

Use a Venice vision model to describe an image, write alt text, or transcribe
visible writing. The app accepts local PNG, JPEG, and WebP images up to 25 MB.

## Open the app

Run `venice-ai-image-to-text` after using the
[Linux installer](../README.md#install-for-the-current-linux-user). You can also
choose **Venice AI Image to Text** in the applications menu. From the source
checkout, activate the shared Python environment and run
`python venice-ai-image-to-text.py`.

Use **File → Open Image…**, **Save Text…**, **Save Prompt…**, or **Quit**. Use
**Help → About Venice AI Image to Text…** for the application information.

Set `VENICE_API_KEY` in your environment or in a local `.env` or `venice.env`
file. You can also enter it in **Venice API key** in the desktop app.

## Describe an image

1. Select **Open Image…** and choose an image.
2. Select a **Vision model**. The initial choice is **Venice Uncensored 1.2**.
   Select **Refresh Models** to reload available models and prices from Venice.
3. Edit **Instructions** or choose a saved prompt for the result you want.
   For example, enter “Transcribe the visible text, preserving line breaks.”
4. Set **Max tokens** and review **Cost**. The limit includes reasoning
   tokens when the model uses them.
5. Select **Describe Image** to send the image and instructions to Venice.
   Use **Copy Text** or **Save Text…** to keep the result.

![Image to Text showing a local image preview, vision model, cost estimate, and description](../images/image-to-text.png)

*Desktop app running with a local sample image and a mocked Venice response.*

### Save custom prompts

1. Enter the instructions you want to reuse.
2. Click **Save Prompt…** beside the instructions or choose **File → Save Prompt…**.
3. Enter a recognizable name and click **OK**. The prompt is stored locally in
   your application preferences and is available in the prompt dropdown after restarting.
4. Choose a saved prompt from the dropdown to load its complete text into **Instructions**.
   You can edit it before describing an image. Choose **Default instructions** to restore the built-in prompt.

To update a saved prompt, edit its instructions, click **Save Prompt…**, and
confirm replacement of the existing name. Enter a different name to save a
separate prompt. To remove a saved prompt, select it, click **Delete…**, and
confirm. Its current text remains in the instructions editor until you edit it
or choose another prompt.

### Open and save locations

**Open Image…** remembers the directory of the last image you successfully
opened. While an image is loaded, opening the file picker again selects that
image in the list so you can easily choose another nearby image. After
restarting the app, the picker opens in the remembered source directory.

![Open Image dialog with the loaded cedar-lake-poster.png selected](../images/image-to-text-open-dialog.png)

**Save Text…** initially suggests a `.txt` file beside the source image. After
you save a description, subsequent saves suggest the current image's name in
the last successful export directory, even after restarting the app. You can
choose a different directory whenever you save. Canceling or encountering a
file error keeps your previous directory preference.

![Save Description dialog returning to the descriptions directory and suggesting forest-trail.txt](../images/image-to-text-save-dialog.png)

### Cost and billing

The USD estimate uses current model rates, approximate text and image tokens,
and the full completion token limit. Image token counts depend on the model,
so actual charges can differ. The app shows the amount Venice reports after
the request when it is available. If pricing is missing, **Cost** reports that
the estimate is unavailable. Requests can still run with the selected model.

## Command line

List vision models and their USD rates, then use an ID from the first column
to select a model. `--estimate-only` fetches model pricing and reads the image
locally. It sends no image to Venice.

```bash
venice-ai-image-to-text --list-models
venice-ai-image-to-text ./reference.png --model venice-uncensored-1-2 \
    --prompt "Write concise alt text." --max-tokens 1024 --estimate-only
venice-ai-image-to-text ./reference.png --model venice-uncensored-1-2 \
    --prompt "Write concise alt text." --max-tokens 1024 > description.txt
```

Use the same model, prompt, and token limit on both commands to estimate a
particular request. During generation, the CLI sends the estimate, charges
reported by Venice, and any warnings to standard error. Standard output
contains the description, so it can be piped or redirected.
