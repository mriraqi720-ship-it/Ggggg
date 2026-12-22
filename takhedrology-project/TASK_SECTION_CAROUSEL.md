TASK: Extend the EXISTING drug image system to support section assignment and section carousels.

IMPORTANT:
Do NOT create a second image system.
Do NOT create a separate "section images" upload system.
Do NOT remove or redesign the existing drug image/cover system.

We already have one image system where:
- images are added to a drug
- one image can be selected as the drug cover

We want to EXTEND this same system.

==================================================
1. IMAGE MODEL
==================================================

Each drug image must support two independent properties:

1. Cover status
2. Section assignment

Conceptually:

    Image
    ├── is_cover
    └── section_id (nullable)

Rules:

- is_cover = true → this is the drug cover.
- section_id = NULL → image is not assigned to a section.
- section_id = X → image belongs to that specific section.
- Cover status and section assignment are independent.

Therefore an image may be:
- cover only
- section image only
- both cover and section image
- neither

Do NOT force the cover image to belong to a section.

==================================================
2. ADMIN IMAGE UI
==================================================

Keep the existing "📷 Images" interface.

Do NOT create another menu such as:
    "Section Images"

Inside the existing image list, every image should show:

    🖼️ Image

    [ Cover status ]

    📍 Section: <current section>

The section line itself should be clickable.

Example:

    📍 Section: Dosage

When clicked, show the available sections for THIS drug:

    📍 Choose section

    [ 📋 General Information ]
    [ ✅ Indications ]
    [ ⛔ Contraindications ]
    [ 💊 Dosage ]
    [ ⚠️ Side Effects ]
    [ 🚫 No section ]

The exact section list must come dynamically from the drug's existing sections.

Do NOT hard-code section IDs.

==================================================
3. SECTION ASSIGNMENT
==================================================

When the admin selects a section:

- save the relationship for that image
- keep the existing image
- do not duplicate the media record
- do not upload the image again
- update only its section assignment

Selecting:

    🚫 No section

must set section_id = NULL.

==================================================
4. COVER
==================================================

Keep the current cover-image mechanism.

The existing "set as cover" functionality must continue working.

Do NOT replace it with section assignment.

Cover selection and section selection are separate actions.

==================================================
5. SECTION READER
==================================================

Modify the existing reading view.

When the user opens a section:

1. Resolve the exact section_id.
2. Query images assigned to that section.
3. Order them by their existing display order.
4. If there are no images:
   - display the section normally.
5. If there is one image:
   - display that image above the section content.
6. If there are multiple images:
   - display ONLY the current image.
   - provide carousel navigation.

The drug cover MUST NOT be used as a fallback section image.

==================================================
6. CAROUSEL
==================================================

For example, if Dosage has 3 images:

    Image 1
    Image 2
    Image 3

the user initially sees:

    [ Image 1 ]

    ● ○ ○

Then navigation changes it to:

    [ Image 2 ]

    ○ ● ○

Then:

    [ Image 3 ]

    ○ ○ ●

Use the existing carousel/navigation architecture if possible.

Do NOT display all section images simultaneously.

The carousel state must belong to the current section.

When the user moves to another section, load that section's own images.

==================================================
7. IMPORTANT: COVER IMAGE MUST NOT APPEAR
==================================================

This is a critical bug in the current implementation.

Do NOT use the drug cover image when rendering a section unless that exact image has ALSO been explicitly assigned to that section.

The query must be based on:

    current section_id

not merely:

    drug_id

==================================================
8. DATABASE / ARCHITECTURE
==================================================

Inspect the current media/image architecture first.

If the existing section_media relationship is correct and reusable, use it.

Do NOT create duplicate media tables.

Do NOT create a second image entity.

Do NOT duplicate uploaded files.

If the current section_media implementation is incomplete or incorrect, fix it minimally.

Preserve existing database data.

Create an Alembic migration only if a schema change is actually required.

Do NOT reset or recreate the database.

==================================================
9. DISPLAY ORDER
==================================================

Multiple images assigned to the same section must have a deterministic order.

Use the existing display_order mechanism if it already exists.

The admin should be able to maintain the order using the existing architecture.

Do not add a complicated drag-and-drop system unless the current UI already supports it.

==================================================
10. BACKWARD COMPATIBILITY
==================================================

Existing functionality must remain unchanged:

- adding drug images
- deleting images
- selecting a cover image
- displaying the cover
- existing drug reader
- existing section reader
- admin editor
- Edit-from-reading-view
- formatting
- importer
- database contents

Images with:

    section_id = NULL

must continue behaving as normal unassigned drug images.

==================================================
11. TESTING
==================================================

Before changing code, inspect the current implementation and explain briefly:

- current image model
- current cover mechanism
- current section_media implementation
- exact reason the current carousel only shows the cover
- files/functions that need modification

Then implement the minimal correction.

Add dedicated tests for:

1. Assigning an image to a section.
2. Removing section assignment.
3. Cover and section assignment being independent.
4. Section with no images.
5. Section with one image.
6. Section with multiple images.
7. Multiple sections having independent image sets.
8. Cover image not being used as section image unless explicitly assigned.
9. Carousel navigation changing only the current section image.

Run:

    pytest -q

All existing tests must continue passing.

==================================================
12. LIVE TELEGRAM TEST
==================================================

After tests pass:

- restart the existing bot using the existing run.sh
- ensure exactly one Takhedrology instance is running
- verify Telegram polling starts
- do NOT create duplicate bot processes

Perform a real manual/live verification:

1. Choose an existing drug.
2. Add at least two images.
3. Assign both images to the same section.
4. Set one of them as the cover.
5. Open the drug cover → verify cover works.
6. Open the assigned section → verify the section shows its first image.
7. Navigate → verify the second image appears.
8. Open another section with no assigned images → verify the cover does NOT appear there.
9. Assign another image to the second section.
10. Verify each section displays only its own images.

Do not claim success based on code inspection alone.

==================================================
FINAL REPORT
==================================================

Report:

- Files modified.
- Database/migration changes, if any.
- How section assignment works.
- How cover assignment remains separate.
- How the carousel works.
- Tests added.
- pytest result.
- Live Telegram verification result.
- Confirm that no second image system was created.
- Confirm that no existing image/cover functionality was broken.

Do NOT implement any other feature after this task. IMPORTANT UI CONSTRAINT:

Do NOT introduce any new emojis.

The project is moving toward removing emojis from the bot UI entirely.

Therefore:
- Do not add emoji to new buttons.
- Do not add emoji to section labels.
- Do not add emoji to image controls.
- Do not add emoji to carousel navigation.
- Do not replace existing text with emoji.
- Preserve existing UI behavior while avoiding any new emoji.

Use clean text labels instead, for example:

[ Images ]
[ Cover ]
[ Section: Dosage ]
[ Change section ]
[ No section ]
[ Previous ]
[ Next ]

Do not perform a global emoji-removal refactor in this task.
Only ensure that the new image/section functionality introduces ZERO new emojis.
