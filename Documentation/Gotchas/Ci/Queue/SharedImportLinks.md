# One changed source file repeats most tests

Test reuse was expected to repeat only the tests that use a changed source file.
The dependency record links files, not functions. The adapter registry loads adapters on demand, so one process links the registry to every adapter that any test used.
In the records of [run 52171470970](https://github.com/TryUniCAD/Kit/actions/runs/52171470970), a change to a median `src` file reached 99.9% of the recorded in-process test time.

Following the links of each worker process separately gave the same median.
A smaller result needs one process for each test module.
