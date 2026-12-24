# AxonProof

AxonProof counts axons and measures g-ratios in toluidine blue nerve sections, and a person checks the result in the browser.

![The review page with 24 fibres and their inner and outer lines](docs/lines.png)

The computer draws the inner and outer line of every fibre. You check a random sample without knowing the genotype, fix the lines that are
wrong, and the report shows how far off the computer was. Everything stays on your own computer. There is no login and no upload.

> AxonProof has not been validated yet against hand tracing on independent animals. Until then, do not use it as the only evidence in a paper.

## Install

You do this once. It takes about 10 minutes and several GB of disk space.

**Mac** with an M1 chip or newer and macOS 14 or newer. Open **Terminal**, paste this line and press Enter.

```
curl -LsSf https://raw.githubusercontent.com/Hackmoses/axonproof/main/install.sh | bash
```

**Windows** 10 or 11. Open **PowerShell**, paste this line and press Enter.

```
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/Hackmoses/axonproof/main/install.ps1 | iex"
```

**Linux** uses the Mac line. Macs with an Intel chip do not work, because one of the packages no longer supports them.

To check the installation, open a new window and type `axonproof example`. It measures a drawn nerve with known answers and must end with
`example ok`.

To update, paste the same line again. To remove AxonProof, delete the folder `axonproof` in your home folder.

## Use

Double-click **AxonProof** on your Desktop, or type `axonproof` in Terminal or PowerShell. The start screen opens in your browser.

![The start screen with a list of images and what was found about each](docs/start.png)

1. **Choose folder.** One main folder per study, with the raw microscope files in it. Make a folder for every strain and batch inside it if you
   like. AxonProof finds the images in all of them and remembers the main folder.
2. **Measure.** The button shows the percentage and each image shows its own progress. The first image is finished on its own, so you soon
   have one to look at. Blurry, overexposed and repeated images are found and left out of the review.
3. **Start review.** Look at every fibre and fix the lines that miss the edge. Plan 10 to 20 minutes per nerve. You can stop and carry on
   later.
4. **View results.** One row per mouse, on the screen and as files. After a review the values are corrected with what you found.

![The results with one row per mouse](docs/results.png)

(Made-up numbers.)

Mouse, genotype and age are optional. If your folders are called `WT` and `Mouse 1`, the first two are filled in for you.

```
Main folder/                    you choose this one, once
├── WT/
│   ├── Mouse 1/
│   └── Mouse 2/
├── C3 het/
│   └── Mouse 3/
└── AxonProof/                  made by AxonProof
    ├── Combined/
    │   ├── per_mouse.csv       use this one for statistics
    │   ├── per_group.csv       mean and standard deviation per genotype
    │   ├── all_samples.csv     one row per image
    │   └── For graphs/
    │       └── all_axons.csv   every axon of every image
    ├── Samples/                one folder per image, with its picture, masks, table and Fiji outlines
    ├── Review/                 your decisions
    └── Working files/          you never need to open this
```

Keep all strains in one main folder. The review mixes them and hides the names, and that only works when they are together.

When you start a review it asks for your name, which is optional. Several people can review the same study, each under their own name, on the
same computer or on a copy of the main folder.

You can also work without the start screen.

```
axonproof measure FOLDER
axonproof review FOLDER
axonproof report FOLDER
```

## Images that work

- 60x brightfield, about 0.22 um per pixel, a field or a whole stitched nerve, one 2D picture per file, `.tif`, `.ome.tif` or `.png`
- the raw file from the microscope, without a scale bar or labels
- in focus. In our test, slightly softer focus changed the g-ratio of the same fibres by 0.026
- the inside of the axons bright, but not pure white
- the same settings for every animal in a study

## More

- [Every step, file and column, how it works and how accurate it is](docs/DETAILS.md)
- [Rules for reviewers](RULES.md), to agree on before you start

## Credit and licence

If you use AxonProof, please cite this repository (see [CITATION.cff](CITATION.cff)) together with AxonDeepSeg, which finds the axons.

> Zaimi A, Wabartha M, Herman V, Antonsanti P-L, Perone CS, Cohen-Adad J. AxonDeepSeg: automatic axon and myelin segmentation from
> microscopy data using convolutional neural networks. *Scientific Reports* 8, 3816 (2018). https://doi.org/10.1038/s41598-018-22181-4

AxonProof is free under the [MIT licence](LICENSE), and so is [AxonDeepSeg](https://github.com/axondeepseg/axondeepseg). The code was written
with help from Claude (Anthropic).
