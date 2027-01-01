# Atlas renderer measurements

Times are milliseconds. The frame columns show median and p95 across 60 camera frames. Slow counts intervals above 20 ms. Input columns show p95 through the second animation frame. The label column gives the minimum visible count. RSS and JS heap are end samples in MiB.

| Nodes | Renderer | First | Median | p95 | Slow | Key | Pointer | Labels | DOM | RSS | JS heap |
| ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | svg | 321.1 | 16.6 | 17.6 | 0 | 34.7 | 34.1 | 32 | 1,504 | 425 | 1.3 |
| 500 | canvas2d | 17.6 | 33.3 | 50.2 | 52 | 63.4 | 36.4 | 32 | 2 | 649 | 1.4 |
| 500 | webgl2 | 98.1 | 16.7 | 17.4 | 0 | 44.5 | 34.2 | 32 | 2 | 658 | 2.0 |
| 500 | cached | 30.6 | 16.7 | 17.6 | 0 | 38.4 | 37.6 | 32 | 2 | 396 | 1.7 |
| 2,000 | svg | 46.6 | 16.6 | 17.6 | 1 | 37.2 | 37.2 | 32 | 6,004 | 791 | 5.1 |
| 2,000 | canvas2d | 6.6 | 117.2 | 183.8 | 58 | 256.0 | 49.4 | 32 | 2 | 757 | 3.8 |
| 2,000 | webgl2 | 15.3 | 16.7 | 17.5 | 1 | 37.9 | 35.3 | 32 | 2 | 760 | 3.0 |
| 2,000 | cached | 26.1 | 16.7 | 17.5 | 0 | 37.4 | 36.2 | 32 | 2 | 427 | 2.2 |
| 10,000 | svg | 233.0 | 33.5 | 50.6 | 55 | 69.1 | 34.1 | 32 | 30,004 | 894 | 4.2 |
| 10,000 | canvas2d | 16.1 | 433.3 | 499.5 | 60 | 865.5 | 36.7 | 32 | 2 | 671 | 1.9 |
| 10,000 | webgl2 | 29.5 | 16.7 | 17.6 | 1 | 34.9 | 47.1 | 32 | 2 | 785 | 4.9 |
| 10,000 | cached | 12.5 | 16.6 | 17.6 | 0 | 37.4 | 34.3 | 32 | 2 | 460 | 2.7 |
| 25,000 | svg | 527.0 | 84.1 | 116.7 | 60 | 103.6 | 34.1 | 32 | 75,004 | 775 | 13.7 |
| 25,000 | canvas2d | 23.1 | 1350.2 | 1450.8 | 60 | 2700.1 | 37.4 | 32 | 2 | 593 | 2.3 |
| 25,000 | webgl2 | 19.5 | 16.7 | 17.5 | 0 | 36.8 | 36.7 | 32 | 2 | 601 | 2.8 |
| 25,000 | cached | 19.6 | 16.7 | 17.4 | 0 | 36.1 | 36.3 | 32 | 2 | 497 | 3.3 |

## Repeat measurements

| Nodes | Renderer | Median | p95 | Slow | Key | Pointer | RSS |
| ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| 500 | webgl2 | 16.6 | 17.6 | 0 | 36.6 | 35.2 | 410 |
| 2,000 | webgl2 | 16.7 | 17.7 | 0 | 36.3 | 43.5 | 415 |
| 10,000 | webgl2 | 16.7 | 17.5 | 0 | 35.3 | 35.6 | 470 |
| 25,000 | webgl2 | 16.7 | 17.6 | 0 | 36.0 | 36.3 | 479 |

See [method and limitations](README.md) before comparing memory or interpreting the frame budget.
