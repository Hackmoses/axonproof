# AxonProof

**Axon counts and g-ratios from toluidine blue nerve sections, checked by a person.**

AxonProof counts myelinated axons and measures g-ratios in 60x toluidine blue brightfield sections of peripheral nerve. The computer draws
the first version of every outline, a person who does not know the genotype checks a fair sample of them in the browser, and the report shows
how far the two were apart. Everything runs on your own computer, so there is no login and no image is ever uploaded.

![The review page with 24 fibres and their inner and outer lines](docs/lines.png)

> **Status.** AxonProof has not yet been validated against hand tracing on independent animals. Until that is done, use it to explore your
> data and not as the only evidence in a publication.

## Contents

1. [What it does](#what-it-does)
2. [What you need](#what-you-need)
3. [Install](#install)
4. [Quick start](#quick-start)
5. [Step 1, measure](#step-1-measure)
6. [Step 2, review](#step-2-review)
7. [Step 3, report](#step-3-report)
8. [Optional, blind tracing](#optional-blind-tracing)
9. [Where everything is stored](#where-everything-is-stored)
10. [Every column explained](#every-column-explained)
11. [How it works](#how-it-works)
12. [How accurate it is](#how-accurate-it-is)
13. [Limits](#limits)
14. [Using it in a study](#using-it-in-a-study)
15. [Reproducing a result](#reproducing-a-result)
16. [Problems and answers](#problems-and-answers)
17. [For developers](#for-developers)
18. [Credit and licence](#credit-and-licence)

## What it does

The **g-ratio** is the diameter of the axon divided by the diameter of the whole fibre, so a lower number means thicker myelin. Measuring it
by hand is slow, and automatic tools can place the edge wrongly without anyone noticing. AxonProof joins the two approaches.

```mermaid
flowchart LR
  A[Your images] --> B[AxonDeepSeg finds the axons]
  B --> C[AxonProof cleans them up and draws both edges]
  C --> D[You fix and approve a random sample]
  D --> E[Report before and after your check]
```

- **Count.** Axons per image and per square millimetre, with false axons removed.
- **G-ratio.** For every fibre and per axon size, because genotypes should only be compared at the same axon size.
- **Warnings.** Blurry, overexposed, washed-out and duplicate images, and images that show the same fibres, are found before they reach your results.
- **Blinded review.** The images appear under codes in random order, and every decision is saved with your initials and the time.
- **An error you can report.** The random sample shows how far the script is off in each nerve, and the report corrects for it.

## What you need

| | |
|---|---|
| Computer | Mac with Apple Silicon (M1 or newer) and macOS 14 or newer, or Linux. Windows is untested |
| Disk space | several GB, mostly for the software that AxonDeepSeg needs |
| Internet | only for the installation and the first run |
| Images | one 2D brightfield image per file, 60x, about 0.22 um per pixel |
| Browser | any recent one |

You do not need a graphics card, Python knowledge, napari or Fiji.

## Install

You do this once, and it takes about 10 minutes.

1. On this page click **Code**, then **Download ZIP**, and unzip it. If you use git, `git clone` works as well.
2. Open **Terminal**. Type `cd` and a space, drag the unzipped folder onto the window, and press Enter.
3. Type

   ```
   bash setup.sh
   ```

   It installs everything into a folder called `env` inside this one and touches nothing else on your computer. At the end it tests itself
   and says `Setup finished`.
4. Type

   ```
   bash run.sh --example
   ```

   This measures a drawn nerve whose true values are known. The first run also downloads the two AxonDeepSeg models, about 340 MB each.
   It must end with `example ok`, which means that your computer gives the published numbers.

To remove AxonProof, delete the folder. If you move the folder, run `bash setup.sh` again.

## Quick start

```
bash run.sh               # measure everything in the images folder
bash review.sh            # check the result in the browser
bash review.sh --report   # numbers before and after your check
```

## Step 1, measure

Put the raw microscope files (`.ome.tif`, `.tif`, `.tiff` or `.png`) straight into the `images` folder without subfolders, give every file its
own name, and type

```
bash run.sh
```

You can put 50 files in at once. Each file is processed on its own, and when you add new images later, only the new ones go through
AxonDeepSeg.

**Good images make the biggest difference.**

- Use the raw file from the microscope and not a screenshot or an image with a scale bar or labels.
- Keep the nerve in focus, because blur moves the edges and changes the g-ratio.
- Lower the light until the inside of the axons is bright but not pure white.
- Use the same settings for every animal in a study.

**Pixel size.** It is read from the file. If the file does not say, the program asks you to give it, for example
`bash run.sh --pixel 0.21667`.

### Looking at the result

Open `results/NAME/NAME_overlay.png` for each image. The colours mean

| Colour | Meaning | Counted | In the g-ratio |
|---|---|---|---|
| green | normal | yes | yes |
| orange | odd shape, grey inside, odd g-ratio or unclear outer edge | yes | no |
| blue | cut by the image frame, a fold or the edge of the nerve | yes | no |
| violet | out of focus | yes | no |
| red | thrown out, not an axon | no | no |
| yellow | outer edge of the myelin | | |
| dark pink | edge of the nerve | | |

![Part of an overlay with green axons and yellow outer edges](docs/overlay.png)

### Warnings

The `warning` column in `results/summary.csv` is empty for a usable image.

| Warning | What it means | What to do |
|---|---|---|
| `BLURRY` | more than half of the axons are out of focus | use the count with care, retake the image for the g-ratio |
| `OVEREXPOSED` | over 20% of the axon area is pure white, which hides the edge | use the count, retake with less light for the g-ratio |
| `many odd axons` | over a quarter of the axons are marked orange | look at the overlay, this can be real in diseased nerve |

## Step 2, review

Read [RULES.md](RULES.md) first and agree on the rules with everybody who will review. Then type

```
bash review.sh
```

The program asks for your initials and opens a page in your browser. Keep the Terminal window open while you work. Nerves come one at a time
under codes such as Nerve 07, and each one has about 10 pages.

| Pages | What you see | What you do |
|---|---|---|
| **Lines** | 24 random fibres per page, 40 for each of three axon sizes | tap a fibre whose lines miss the edge, fix it, then approve the page |
| **Please confirm** | fibres that may have split myelin, and fibres with a narrow middle that were found as two halves and joined | yellow is what counts now, a dashed line is the other possibility. Tap a fibre and press Tab to change it |
| **Doubtful axons** | axons that only one of the two AxonDeepSeg models found | yellow is counted and red is not, tap one to look closer and choose **Count** or **Not an axon** |
| **Missed axons** | 3 random squares of the nerve | tap an axon that has no lines to add it |

Every small picture opens large when you tap it or pinch on it, at its real place in the nerve. From there you can zoom out as far as you like,
**Whole nerve** jumps to the full picture with a circle around the axon, and Esc brings you back to the page. On the doubtful pages you can
also point at an axon and press C to switch it without opening it.

A mark inside a fibre that is already counted, or on its line, is refused, and that fibre opens instead so that you can fix its line.

Only the wrong ones need a click. When every page is approved you see a short summary, and the next nerve opens after you press
**Approve nerve**. You can stop whenever you like with Ctrl+C in Terminal, and the same command carries on where you were.

### Fixing a line

![One fibre opened for fixing](docs/fix.png)

Tap a fibre to open it, then drag the inner or the outer line. Only the short stretch that is drawn thicker moves, and it stays exactly where
you leave it. The [ and ] keys make that stretch shorter or longer, and zooming in makes every pull finer.

You can also fix the fibres around it. Tap a nearby fibre and it opens where it is, and what you changed on the first one is saved. Approve or
Esc brings you back to the one before.

If your line goes around a second counted axon, for example the other half of a fibre with a narrow middle, that second axon is taken out of
the count when you approve.

To redraw a line, press **Draw**. Start on the line, draw the right edge and end on the same line, and only that stretch is replaced. Draw a
full loop to replace the whole line. A drawn line is never moved to an edge, and the page goes back to dragging afterwards.

Where the script was unsure it also offers a second outline as a dashed white line, and Tab switches to it.

| Button | Key | What it does |
|---|---|---|
| Approve | Space | accept the lines, or the whole page |
| Reject lines | X | the edge cannot be seen, so the axon stays in the count and leaves the g-ratio |
| Not an axon | N | remove it from the count |
| Draw | D | redraw part of a line, or all of it |
| Shorter or longer pull | [ and ] | how much of the line moves with a drag |
| Other outline | Tab | use the second suggestion |
| Undo | Z | take back the last step |
| Hide lines | H | hide the lines while you hold the key |
| Back | Esc | leave without saving |
| Count or not | C | switch the doubtful axon under the pointer |
| Whole nerve | W | see the whole nerve, zoom in and tap any axon. With a fibre open, show where it lies |
| Approve nerve | Enter | finish this nerve and open the next one |
| Arrows | left, right | previous or next page |
| Zoom | + and -, pinch, 0 | zoom in, zoom out, fit |

To move the picture, drag an empty place, use two fingers on a trackpad, or hold Shift and drag.

## Step 3, report

When everybody has finished, type

```
bash review.sh --report
```

This shows the real file names, so do it last. The most useful columns of `review/report.csv` are

| Column | Meaning |
|---|---|
| `script_axons` and `reviewed_axons` | the count before and after your check |
| `estimated_axons` | the reviewed count, with what you found in the 3 squares carried over to the whole nerve |
| `script_error_...` | how far the script's g-ratio is off in the random sample, as script minus person |
| `corrected_median_g_...` | the script's median g-ratio with that error taken away |
| `pages_too_fast` | pages approved in under half a second per fibre. If that is more than a quarter of them, `note` tells you not to use `script_error` |
| `shares_fibres_with` | other images that show the same fibres |

## Optional, blind tracing

Fixing a line starts from the script's line, so it cannot prove that the script is right. For that, trace fibres from nothing.

```
bash review.sh --trace NAME NAME
```

Name at least one image per genotype, exactly as it is called in the `results` folder. You then trace 30 fibres in each image, mixed together
and without seeing any outline. Draw around the inner edge of the dark ring and press Enter, then draw around the outer edge and press Enter.

![A fibre ready for blind tracing, with a dot in the middle](docs/trace.png)

`bash review.sh --report` then compares the two and prints the mean difference with its 95% confidence interval. The single fibres are in
`review/traced_fibres.csv`.

## Where everything is stored

```
axonproof/
├── images/                         your raw images, never changed
├── results/                        made by run.sh
│   ├── summary.csv                 one row per image
│   └── NAME/                       one folder per image
│       ├── NAME_overlay.png        picture with the lines
│       ├── NAME_fibres.csv         one row per axon
│       ├── NAME_axons.zip          inner lines, open in Fiji
│       ├── NAME_outer.zip          outer lines, open in Fiji
│       ├── NAME_other.zip          second suggestions for unclear edges
│       ├── NAME_doubtful.json      axons only one model found
│       ├── NAME_region.png         the area counted as nerve
│       ├── NAME_seg-axon.png       raw AxonDeepSeg output, axons
│       ├── NAME_seg-myelin.png     raw AxonDeepSeg output, myelin
│       └── second/                 output of the second AxonDeepSeg model
└── review/                         made by review.sh
    ├── decisions_INITIALS.csv      every decision, one line each
    ├── key_do_not_open.json        which code is which image
    ├── report.csv                  one row per nerve and reviewer
    ├── traced_fibres.csv           blind tracing against the script
    └── approved/NAME/              lines and fibres after the review
```

The images, results and review folders are ignored by git, so your data cannot be uploaded to GitHub by accident. To back up a study, copy
the whole folder without `env`.

Do not measure the g-ratio from the `seg` pictures. They still contain false axons and fibres that are stuck together.

## Every column explained

<details><summary><b>results/summary.csv</b>, one row per image</summary>

| Column | Meaning |
|---|---|
| `image` | file name without its ending |
| `axons` | all counted axons |
| `normal`, `check`, `cut_by_edge`, `blurry` | how many of them are green, orange, blue and violet |
| `median_g`, `mean_g`, `sd_g` | g-ratio of the green axons |
| `median_axon_um` | median axon diameter of the green axons |
| `median_g_under2um`, `median_g_2to4um`, `median_g_over4um` | median g-ratio per axon diameter |
| `split_myelin` | fibres with a second dark ring around the first. They are orange until a person has confirmed them |
| `joined` | fibres with a narrow middle that were found as two halves and joined. They are orange too |
| `n_under2um`, `n_2to4um`, `n_over4um` | number of green axons behind each of those medians |
| `too_thin_to_measure_well` | green axons with myelin under 0.7 um, where a light microscope reaches its limit |
| `bundle` | whether the nerve edge was found automatically or drawn by you |
| `axons_per_mm2` | density inside the nerve edge |
| `overexposed_percent` | share of the axon area that is pure white |
| `warning` | see [Warnings](#warnings) |
| `corrected_by_you`, `automatic_vs_you` | filled in when you corrected the axons in Fiji |
| `pixel_um` | pixel size that was used |
| `version` | version that measured the image |
| `shares_fibres_with` | other images that show the same fibres, and the share of this image's axons that are in them |

</details>

<details><summary><b>results/NAME/NAME_fibres.csv</b>, one row per axon</summary>

| Column | Meaning |
|---|---|
| `id` | number of the axon, the same as in the Fiji files |
| `x`, `y` | position in pixels |
| `status` | normal, check, cut by edge or blurry |
| `why` | the reason for `check`, which is odd shape, grey core, odd g-ratio, unclear edge, split myelin or narrow middle |
| `axon_diameter_um` | diameter of a circle with the same area as the axon |
| `fibre_diameter_um` | the same for the axon with its myelin |
| `myelin_thickness_um` | half of the difference between the two |
| `g_ratio` | axon diameter divided by fibre diameter |

</details>

<details><summary><b>review/report.csv</b>, one row per nerve and reviewer</summary>

| Column | Meaning |
|---|---|
| `image`, `nerve`, `reviewer` | real name, code and initials |
| `approved`, `pages_done`, `pages` | how far the review has come, numbers stay empty until the nerve is approved |
| `split_myelin` | fibres with a possible second ring of myelin. Compare it between genotypes |
| `joined` | fibres that the script joined from two halves |
| `script_axons` | automatic count |
| `removed`, `added`, `reviewed_axons` | your changes and the count after them |
| `axons_in_squares`, `script_in_squares` | axons in the 3 random squares after and before you looked for missed ones |
| `estimated_axons`, `estimated_axons_per_mm2` | the count for the whole nerve with that difference carried over |
| `fibres_checked` | size of the random sample |
| `lines_fixed`, `left_out`, `not_axons` | fibres in the sample that you fixed, rejected or removed |
| `extra_lines_fixed` | fixes outside the sample, which are listed but do not change the numbers here |
| `script_median_g_...` | automatic median per axon size |
| `script_error_...` | mean of script minus person in the sample |
| `corrected_median_g_...` | automatic median with that error taken away |
| `checked_median_g_...` | median of the checked sample alone |
| `median_seconds_per_page`, `pages_too_fast` | time spent on the pages. Pauses count as 10 minutes at most, and a square needs at least 3 seconds |
| `note` | says when an image was measured again after the review, or was reviewed too fast |
| `shares_fibres_with` | the same as in `summary.csv` |

</details>

<details><summary><b>review/approved/NAME/..._fibres.csv</b>, one row per axon after the review</summary>

| Column | Meaning |
|---|---|
| `id`, `x`, `y`, `axon_diameter_um`, `g_ratio` | as above, with your lines where you fixed them |
| `script_g_ratio`, `script_status` | what the script had |
| `lines` | person, script, or none for an axon you added to the count |
| `left_out` | yes if you rejected the lines |
| `in_random_sample` | yes if the fibre belongs to the random sample |

</details>

## How it works

<details><summary>From image to g-ratio</summary>

1. **Read the image.** It becomes an 8-bit grey picture. If a few specks squeeze the tissue into less than 40% of the grey range, the tissue
   is stretched so that pale images can be measured.
2. **Find the axons.** The AxonDeepSeg model `model_seg_generalist_light` marks axons and myelin.
3. **Clean up.** Objects under 0.7 um are dropped, and so are objects without a myelin ring around at least 70% of their edge. Axons of 2 um
   and more with thin myelin are kept when the image itself shows a dark ring around at least three quarters of them.
4. **Fill half-filled axons.** Where the model marked only part of an axon, the bright inside is followed up to the myelin.
5. **Place the inner edge** halfway between the brightness of the axon and that of the myelin. A thin end is dimmer than the rest of the axon,
   so it is judged against its own surroundings and followed when it is narrow, points away from the axon and is dark all round.
   Two halves of a fibre with a narrow middle are joined when they lie within 3 pixels of each other, the way between them is bright, and
   both are about equally bright. They are marked `narrow middle` for a person to confirm.
6. **Place the outer edge.** Rays run outward from the axon to the first real step from dark to light. Fibres that touch are separated along
   the lighter seam between them.
7. **Follow corners, tails and folds.** Fibres are often not round, so dark myelin that the rays missed is added when it is joined to the
   fibre. When the edge cannot be told, the fibre is marked `unclear edge` and stays out of the g-ratio.
   Pale dots, cracks and small pockets inside the myelin are filled, unless they are as light as white tissue. A narrow strip that runs more
   than 1.4 times the usual myelin thickness away from the axon is taken for tissue between two fibres and cut off.
8. **Look for split myelin.** Myelin can have a grey or pale gap between its layers. If it gets dark again within about 2.6 um, and that
   second ring goes at least 70% of the way round, the outer edge moves to its far side. If it goes 45 to 70% of the way round, the edge
   stays and the larger outline is offered. Both are marked `split myelin` for a person to confirm. Grey without a dark ring behind it is
   taken as Schwann cell cytoplasm and left out.
9. **Find the nerve.** The nerve is the area where axons are dense. Patches holding under 10% of the axons are left out.
10. **Judge the focus** of every axon from how sharp its inner edge and that of its neighbours is.
11. **Measure.** The g-ratio is the square root of the axon area divided by the fibre area, which equals the ratio of the two diameters.
12. **Compare the images with each other.** Two images share an area when one can be shifted so that at least 20 axons, and more than 40% of
    those in the shared part, fall on each other. A picture that was rotated, mirrored or taken at another zoom is not recognised.

A second AxonDeepSeg model, `model_seg_generalist_BF_light`, runs on every image as well. It never changes a measurement. It only points out
axons that the two models disagree about, so that a person can decide.

</details>

<details><summary>From review to corrected numbers</summary>

- The random sample has 40 fibres for each of three axon sizes (under 2, 2 to 4 and over 4 um). It is drawn from the green and orange axons
  and is the same for every reviewer.
- The error of the script is the mean of script minus person over the green axons in the sample. A fibre that you left as it was counts as an
  error of zero.
- The corrected median is the script's median over all green axons in that size group minus this error. This keeps the precision of the many
  automatic fibres and takes out what the script gets wrong on average.
- For the count, the ratio of axons after and before your check in the 3 squares is applied to the whole nerve.
- Decisions belong to one measurement of an image. If the outlines change, the old decisions stay in the file but no longer count.

</details>

## How accurate it is

These numbers come from drawn pictures with known answers, because that is the only place where the truth is known exactly. Real tissue is
harder.

**The example nerve in this repository**, with 214 axons, where 205 were found and none were false.

| Axon diameter | Fibres | Mean g-ratio error |
|---|---|---|
| under 2 um | 44 | -0.059 |
| 2 to 4 um | 72 | -0.014 |
| over 4 um | 89 | -0.001 |

**Angular fibres**, drawn with corners, tails and touching neighbours. Of these, 8% of the outlines on white tissue and 2% on grey tissue
were more than 10% too small, and none were more than 10% too big.

**Thin ends of axons** were tuned on three fibres that a person had fixed, so those are not an independent test. Two of the three now come
closer to the hand-drawn axon, and the third has an end that is too faint. On six real images 2 to 6% of the axons became longer and the median
g-ratio of all axons moved by 0.002 at most. The same fibres photographed twice agreed as well as before in one pair of images and very
slightly less in the other (standard deviation 0.039 instead of 0.038). In a random sample of 42 of them most were real ends and some were small faint stubs.

**Narrow middles** were tuned on two fibres that a person had joined. In 13 images 78 fibres were joined, 1 to 16 per image, and all but a
handful looked right.

**Split myelin** was tuned on two fibres that a person had fixed, so it still needs an independent test. In 18 images 0.1 to 5% of the fibres
were marked. Most of the clear ones looked right, and the less clear ones are a mix of real layers and tissue that only looks like it. A
picture that is slightly out of focus shows fewer of them, 9 instead of about 27 for the same area.

What is still missing is a comparison with blind hand tracing on animals that were not used to develop AxonProof.

## Limits

- **Small axons read too low.** Under 2 um the myelin is close to what a light microscope can resolve, so do not rest a claim on them alone.
- **Pale axons and axons with almost no myelin can be missed.** This matters most in demyelinating disease, and both models can miss the same
  axon. The random squares are there to catch this.
- **A small axon fused to a fibre** can look like a fold of that fibre.
- **Only tuned for one kind of image**, which is toluidine blue at 60x and about 0.22 um per pixel. Test it yourself before you use another
  microscope, magnification or stain.
- **Unmyelinated axons are not counted.**
- **An axon you add by hand** has no outline. It goes into the count and not into the g-ratio.
- **Blinding is not perfect.** File names are hidden, but a strong phenotype can give the genotype away.

## Using it in a study

1. Decide on the rules, the groups and what counts as good enough before you look at any result.
2. Measure every image with the same version.
3. Have a person review every nerve in the same way, without knowing the genotype.
4. Let a second person repeat 10 to 20% of the nerves, and report how well the two agree.
5. Trace fibres blind in images that were not used to develop AxonProof, with at least one image per genotype.
6. Compare genotypes at the same axon size, against littermates of the same age.
7. **Use the animal as the sample and not the axon.** Average the images of one animal first. A thousand axons from one mouse are still one
   mouse.
8. Report `script_error`, `lines_fixed`, `left_out`, `removed` and `added` for each genotype. If they differ between genotypes, the review
   itself could create a difference.

A sentence for the methods section could read

> Axons were counted and g-ratios measured with AxonProof (version 1.9), which builds on AxonDeepSeg. A reviewer blinded to genotype checked
> a random sample of 120 fibres, all axons on which two models disagreed, and three random fields per nerve.

## Reproducing a result

- `requirements.lock` fixes the version of every package.
- The program stops if an AxonDeepSeg model is not the one it was tested with.
- `bash run.sh --example` compares your computer with the published numbers. Computers round differently, so totals must agree within small
  limits and single fibres can differ slightly.
- `version` in `summary.csv` must be the same for every image in a study.
- With a paper, share the raw images, the `review` folder and the version.

## Problems and answers

| What you see | What to do |
|---|---|
| `bash: run.sh: No such file or directory` | You are in another folder. Go to the AxonProof folder with `cd` first |
| `Run this first: bash setup.sh` | The software is not installed yet, or the folder was moved |
| `CoreML conversion failed ... Falling back to PyTorch` | Harmless. AxonDeepSeg tries a faster mode and then uses the normal one |
| `same picture as NAME` | The same image is in the folder twice. Remove one of them |
| `SAME AREA` | Two images show the same fibres. Keep one of them, or treat them as one area of one animal |
| `NOT DONE` with a pixel size message | The file does not contain its pixel size. Add `--pixel` and the size in um |
| `Measured with an older version` | Type `bash run.sh` again before the review |
| `EXAMPLE DIFFERS` | Your computer gives other numbers. Please open an issue with the full text |
| The page says `Not saved` | The Terminal window was closed. Type `bash review.sh` again, everything before that is safe |
| The browser does not open | Copy the address from Terminal, which looks like `http://127.0.0.1:8765` |
| Many real axons are red | The image is probably blurry, pale or overexposed. Check the `warning` column |

<details><summary>Drawing the nerve edge or correcting axons in Fiji</summary>

You normally do not need this.

- **Nerve edge.** Open `results/NAME/NAME.png`, draw around the nerve, and save it with File > Save As > Selection... as `region.roi` in the
  same folder.
- **Axons.** Drag `NAME_axons.zip` onto the Fiji window, edit the outlines in the ROI Manager, and save all of them as `axons_fixed.zip` in
  the same folder.

Type `bash run.sh` again afterwards. AxonProof uses these two files and never changes them.

</details>

## For developers

| File | What is in it |
|---|---|
| `nerve.py` | finding, outlining and measuring, with its own test |
| `review.py` | the local page's server, the saved decisions and the report, with its own test |
| `review.html` | the review page, without any library |
| `example/make.py` | draws the example nerve |
| `requirements.in`, `requirements.lock` | what is needed, and the exact versions |
| `.github/workflows/test.yml` | installs and tests everything on a fresh Mac and a fresh Linux computer after every change |

```
bash run.sh --test       # outlines, focus, corners and files against known answers
bash review.sh --test    # blinding, saving, undo, restart and report
bash run.sh --example    # the whole way from image to numbers
```

When a measurement rule changes, raise `VERSION` in `nerve.py` and in `CITATION.cff`, and refresh `example/expected.csv`. The review page
only answers to your own computer and refuses requests from other websites.

Bug reports are welcome as an issue. Please include the version, the full text from Terminal and, if you may share it, the image.

## Credit and licence

If you use AxonProof, please cite this repository (see [CITATION.cff](CITATION.cff)) together with AxonDeepSeg, which finds the axons.

> Zaimi A, Wabartha M, Herman V, Antonsanti P-L, Perone CS, Cohen-Adad J. AxonDeepSeg: automatic axon and myelin segmentation from
> microscopy data using convolutional neural networks. *Scientific Reports* 8, 3816 (2018). https://doi.org/10.1038/s41598-018-22181-4

AxonProof is free under the [MIT licence](LICENSE), and so is [AxonDeepSeg](https://github.com/axondeepseg/axondeepseg). The code was written
with help from Claude (Anthropic).
