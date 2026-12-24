# Review rules

Agree on these before anyone opens the images, and do not change them during a study.

## Checking a nerve
- **It is an axon** if it has a dark myelin ring, its centre is inside the dashed nerve edge, and it is at least 0.7 um across.
  Pale axons and axons with thin myelin count too.
- **It is not an axon** if it is dirt, a blood vessel, a grey cell body, a gap between fibres, or a second mark on the same axon.
- **Fix the lines** if you can see at normal size that a line misses the real edge. Do not polish lines that are already right.
- **A fibre with a narrow middle is one fibre** if the same myelin goes around both halves. The line goes around all of it.
- **Split myelin counts as myelin.** If there is a grey or pale gap and then a dark ring again, the outer line goes around the second ring.
- **Grey without a dark ring behind it is not myelin.** It is Schwann cell cytoplasm and stays outside the line.
- **Reject the lines** only if the edge cannot be seen. The axon stays in the count and leaves the g-ratio.
- Never decide by how thick the myelin is or by what you think the genotype is.
- Take the time to look at every fibre. The report marks nerves that were approved too fast.
- Finish every page of every nerve, in the same way. Do not stop early for some nerves.

## Tracing a fibre
- Inner line: where the bright axon meets the dark ring.
- Outer line: where the dark ring ends. Leave out grey cytoplasm.
- Skip only a fibre that cannot be measured, and choose the reason.

## For a study
- Reviewers do not know the genotype. Do not open `review/key_do_not_open.json`, the pictures or the summary until you finish.
- A second person repeats 10 to 20% of the nerves. Report how well the two agree.
- Report the automatic and the reviewed numbers, and `script_error`, `lines_fixed`, `left_out`, `removed` and `added` per genotype.
  If they differ between genotypes, the review itself could create a difference.
- The animal is the sample, not the axon. Average per animal first.
- Fixed lines start from the script's lines, so they cannot prove that the script is right. Blind tracing can.
- Trace fibres on images that were not used to develop the pipeline.
- Decide what is good enough before you see the result. Our suggestion is a mean g-ratio difference within 0.02,
  and about the same in every genotype.
