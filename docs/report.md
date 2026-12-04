# Project Report

## Features and Testing

All features and requirements outlined the project description are completed, alongside Google calendar API integration. The project did not involve any **training**, the CPT's are handcrafted assumptions rather than values learned from training.

- **Features and Deliverables** implemented and their documentation can be found [here](../README.md#documentation-and-requirement-coverage)
- A detailed description of **testing** methodologies and features tested, paired with direct links to their test files can be found [here](testing.md)


## Discussion

### Results

The results that I got for the project were expected relative to my high expectations of creating a useful system that make decisions that exemplify a tradeoff between examination success probabilities and stress levels. Although this was not always the case. In my initial implementation students who experienced higher levels of stress were assigned higher amounts of study hours. This was a direct results of stress having a negative relationship with exam success, which led to the utility function and decision logic pointing towards outcomes with higher amounts of study hours. This was the opposite of the relationship that the system was intended to capture. The ideal relationship was that students experience higher levels of stress would not be overwhelmed with instensive study sessions in order to potentially relieve that stress and ensure that it does not increase.

These initial results lead to me to implement a **stress aware** decision rule. This rule dictates a `stress-aware study limit` which is set by the amount of hours that would be assigned if a student had a lower level of stress. This ensures that given the same inputs for days remaining, concept difficulties and masteries, a student with a higher level of stress never gets assigned more hours than a student with a lower level of stress. Alongside this rule the **utility function** was modified to include this term `0.03 × starting stress index × h²`, which punishes assigning higher amounts of study hours based on the students starting stress index. A low stress student would have a stress index of `0` which zero's out this term, this is intended because a low stress student should be assigned the highest utility action with little regard to stress. This strategy allows us to best balance examination success and stress.

Another important aspect of the system is to dynamically assign study hours to concepts that need it the most. This ensures that a student is best set up to improve on concepts they currently have low mastery in and that more difficult concepts get more attention than easier concepts. For example take a student facing concept difficulties `hard, medium, medium` and has the corresponding masteries of `medium, high, low`, who gets assigned a `focused study` of `3` hours. Concept hours `1, 0, 2` get assigned. The medium difficulty concept with high mastery gets no assigned study hours, while the hard concept with medium mastery gets 1 hour, and the medium difficulty concept with low masery gets assigned 2 hours. This in an important function of the system because logically assigning study hours to concepts that need it the most is critical to maximizing expected examination success through concept mastery increases.


### Potential Improvements

TODO
