# Sightings inbox

Committee members (see `../committee.json`) can publish a coconut palm
sighting by committing the original photo here: an iPhone HEIC or a JPEG,
straight off the camera. The `Coconut sightings` workflow then:

1. reads where the photo was taken from its own GPS metadata, or, if it has
   none, from coordinates in the file name, such as
   `coconut_obs3_-13.129858_-76.363669.jpg`;
2. writes a web copy and a thumbnail to `../img/` with all metadata removed;
3. adds the sighting to `../direct.json` as verified by whoever pushed it,
   and rebuilds `../sightings.json`, which the map reads;
4. deletes the original from this folder.

A photo with no location in its metadata or its name stays here untouched.
Everyone else reports sightings through the issue form, where the committee
reviews them first. The originals committed here stay in the repository's
history, which is public.
